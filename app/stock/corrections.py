from collections import defaultdict
from uuid import uuid4

from app.documents.models import LineCode, ScanResult
from app.documents.schemas import DocumentDetail
from app.documents.service import get_document
from app.marking.codes import parse_sgtin
from app.stock.correction_schemas import Correction
from app.stock.models import MarkedPack
from app.stock.operations import finish_operation, reject
from app.stock.posting import validate_release
from app.users.permissions import Permission
from app.users.service import authorized


async def create(session, actor, data: Correction):
    async with authorized(session, actor, Permission.OPERATE_STOCK) as repos:
        base = await get_document(repos.documents, data.base_document_id)
        if base.status != "posted" or base.kind in (
            "correction",
            "inventory",
            "discrepancy",
        ):
            reject("Нужно исходное проведенное складское основание.")
        doc = await repos.documents.create_operation(
            "correction", actor, str(uuid4()), data.model_dump(mode="json"), base.id
        )
        return DocumentDetail.model_validate(doc)


async def apply(repos, doc, actor, data: Correction, *, inventory=False):
    base = await get_document(repos.documents, data.base_document_id)
    if inventory:
        if base.kind != "inventory" or base.status != "draft":
            reject("Ведомость должна быть открыта.")
    elif base.status != "posted" or base.kind in (
        "correction",
        "inventory",
        "discrepancy",
    ):
        reject("Поправка должна ссылаться на исходную проведенную операцию.")
    cumulative = await repos.stock.correction_deltas(base.id)
    original_quantities = defaultdict(int)
    for movement in await repos.stock.document_movements(base.id):
        original_quantities[
            movement.line_id, movement.lot_id, movement.zone, movement.pack_id
        ] += movement.delta
    stock = await repos.stock.stock_positions()
    allocations, scans, bases = [], [], []
    transfer_totals = defaultdict(int)
    for index, item in enumerate(data.lines, 1):
        origin = await repos.stock.lot_origin(item.lot_id)
        source_line = await repos.documents.line(item.base_line_id)
        if origin is None or source_line is None or source_line.document_id != base.id:
            reject("Строка или партия не относится к основанию.", index)
        lot, receipt_line, receipt = origin
        if (
            receipt.status != "posted"
            or source_line.product_id != receipt_line.product_id
        ):
            reject("Товар партии отличается от исходной строки.", index)
        if base.kind == "receipt" and lot.receipt_line_id != source_line.id:
            reject("Партия другого поступления.", index)
        if inventory and source_line.lot_id != lot.id:
            reject("Партия не соответствует строке ведомости.", index)
        product = (await repos.catalog.products_by_id({receipt_line.product_id}))[
            receipt_line.product_id
        ]
        pack = None
        if product.marked:
            if (
                not item.sgtin
                or parse_sgtin(item.sgtin) != item.sgtin
                or item.sgtin[:14] != product.gtin
                or abs(item.delta) != 1
            ):
                reject("Для маркированной пачки нужны ее SGTIN и дельта ±1.", index)
            pack = (await repos.stock.packs_by_code([item.sgtin])).get(item.sgtin)
            if pack is None:
                if inventory or item.base_movement_id is not None or item.delta < 0:
                    reject(
                        "Неизвестная пачка требует документального уточнения.", index
                    )
                pack = MarkedPack(sgtin=item.sgtin, first_lot_id=lot.id)
                await repos.stock.add_packs([pack])
        elif item.sgtin is not None:
            reject("Для немаркированного товара код пачки не нужен.", index)
        if (
            inventory
            and pack
            and not await repos.stock.pack_in_lot_history(pack.id, lot.id)
        ):
            reject("Принадлежность найденной пачки партии не установлена.", index)
        pack_id = pack.id if pack else None
        key = (source_line.id, lot.id, item.zone, pack_id)
        original_quantity = original_quantities.get(key, 0)
        if item.base_movement_id is not None:
            original = await repos.stock.movement(item.base_movement_id)
            if original is None:
                reject("Исходное движение не найдено.", index)
            movement, movement_line, movement_doc = original
            if (
                movement_doc.id,
                movement_line.id,
                movement.lot_id,
                movement.zone,
                movement.pack_id,
            ) != (base.id, source_line.id, lot.id, item.zone, pack_id):
                reject("Движение не соответствует указанному основанию.", index)
        elif not inventory and (
            base.kind != "receipt" or (item.delta < 0 and original_quantity != 0)
        ):
            reject(
                "Для исправляемого расхода или уменьшения прихода нужна ссылка на движение.",
                index,
            )
        cumulative[key] = cumulative.get(key, 0) + item.delta
        # An omitted receipt unit starts at zero and must remain nonnegative.
        direction = 1 if original_quantity >= 0 else -1
        if not inventory and (original_quantity + cumulative[key]) * direction < 0:
            reject("Поправки изменяют знак исходной операции.", index)
        if pack:
            latest_id = await repos.stock.latest_pack_movement(pack.id)
            if latest_id:
                latest, _, latest_doc = await repos.stock.movement(latest_id)
                same_basis = latest_doc.id == base.id or (
                    latest_doc.kind == "correction"
                    and latest_doc.base_document_id == base.id
                )
                if not inventory and not same_basis:
                    reject(
                        "После исходной операции пачка участвовала в другой операции.",
                        index,
                    )
                if (
                    inventory
                    and item.delta > 0
                    and (
                        latest.lot_id != lot.id
                        or latest.zone != item.zone
                        or latest_doc.kind
                        in ("sale", "customer_return", "supplier_return")
                    )
                ):
                    reject(
                        "Для восстановления этой пачки нужна проверка истории оборота.",
                        index,
                    )
        if base.kind in ("sale", "customer_return"):
            reject(
                "Исправление кассового основания требует разбора исходного чека.", index
            )
        if base.kind == "transfer":
            transfer_totals[lot.id, pack_id] += item.delta
            if item.zone == "main" and item.delta > 0:
                candidates = [
                    r
                    for r in stock
                    if r["lot_id"] == lot.id
                    and r["pack_id"] == pack_id
                    and r["zone"] == "quarantine"
                ]
                if not candidates:
                    reject("Для обратного перемещения нет карантинного остатка.", index)
                await validate_release(repos.stock, candidates[0], index)
        allocations.append(
            (
                product.id,
                abs(item.delta),
                data.reason,
                [(lot.id, item.zone, pack_id, item.delta, item.base_movement_id)],
            )
        )
        scans.append(
            [
                LineCode(
                    raw=item.sgtin,
                    sgtin=item.sgtin,
                    result=ScanResult.ACCEPTED,
                    lot_id=lot.id,
                )
            ]
            if pack
            else []
        )
        bases.append((lot.id, source_line.id))
    if any(transfer_totals.values()):
        reject(
            "Поправка перемещения должна менять обе стороны на одинаковое количество."
        )
    await finish_operation(repos, doc, actor, allocations, data.reason)
    for line, (lot_id, base_line_id), codes in zip(
        doc.lines, bases, scans, strict=True
    ):
        await repos.documents.set_line_basis(line, lot_id, base_line_id, codes)
