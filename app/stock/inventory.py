from uuid import uuid4

from app.documents.models import DocumentLine, LineCode, ScanResult
from app.documents.schemas import DocumentDetail
from app.documents.service import check_draft, get_document
from app.marking.codes import parse_sgtin
from app.stock.correction_schemas import Correction, CorrectionLine
from app.stock.corrections import apply
from app.stock.counts import code_differences
from app.stock.operations import reject
from app.users.permissions import Permission
from app.users.service import authorized


async def get_inventory(repos, doc_id, revision):
    doc = await get_document(repos.documents, doc_id)
    if doc.kind != "inventory":
        reject("Нужна ведомость инвентаризации.")
    check_draft(doc, revision)
    return doc


async def new_line(repos, lot_id, product_id=None, reason=None):
    if lot_id is not None:
        origin = await repos.stock.lot_origin(lot_id)
        if origin is None or origin[2].status != "posted":
            reject("Проведенная приходная партия не найдена.")
        actual_product = origin[1].product_id
        if product_id is not None and product_id != actual_product:
            reject("Товар не соответствует партии.")
        product_id = actual_product
    product = (await repos.catalog.products_by_id({product_id})).get(product_id)
    if product is None:
        reject("Товар не найден.")
    return DocumentLine(
        number=1,
        lot_id=lot_id,
        product_id=product.id,
        declared=1,
        source_name=product.name,
        manufacturer=product.manufacturer,
        unit_price=0,
        reason=reason,
        lots=[],
        scans=[],
    )


async def create(session, actor, data):
    async with authorized(
        session, actor, Permission.OPERATE_STOCK, lock_point=True
    ) as repos:
        rows = await repos.stock.stock_positions()
        lot_ids = sorted({row["lot_id"] for row in rows if row["zone"] == data.zone})
        doc = await repos.documents.create_operation(
            "inventory", actor, str(uuid4()), {"zone": data.zone, "correction_id": None}
        )
        for lot_id in lot_ids:
            await repos.documents.append_inventory_line(
                doc, await new_line(repos, lot_id)
            )
        return DocumentDetail.model_validate(doc)


async def add_line(session, actor, doc_id, data):
    async with authorized(
        session,
        actor,
        Permission.OPERATE_STOCK,
        lock_point=True,
        lock_document_id=doc_id,
    ) as repos:
        doc = await get_inventory(repos, doc_id, data.revision)
        if data.lot_id is not None and any(
            line.lot_id == data.lot_id for line in doc.lines
        ):
            reject("Партия уже включена в ведомость.")
        line = await new_line(repos, data.lot_id, data.product_id, data.reason)
        await repos.documents.append_inventory_line(doc, line)
        await repos.documents.complete_checks(doc)
        return DocumentDetail.model_validate(doc)


def find_line(doc, line_id):
    line = next((line for line in doc.lines if line.id == line_id), None)
    if line is None:
        reject("Строка не относится к ведомости.", line_id)
    return line


async def start(session, actor, doc_id, line_id, data):
    async with authorized(
        session,
        actor,
        Permission.OPERATE_STOCK,
        lock_point=True,
        lock_document_id=doc_id,
    ) as repos:
        doc = await get_inventory(repos, doc_id, data.revision)
        line = find_line(doc, line_id)
        if line.lot_id is None:
            reject("Сначала установите партию найденного товара.", line_id)
        snapshots = await repos.stock.inventory_snapshot(doc.operation["zone"])
        quantity, movements = snapshots.get(line.lot_id, (0, 0))
        rows = await repos.stock.stock_positions()
        codes = sorted(
            row["sgtin"]
            for row in rows
            if row["lot_id"] == line.lot_id
            and row["zone"] == doc.operation["zone"]
            and row["sgtin"] is not None
        )
        await repos.documents.start_inventory_line(
            doc, line, quantity, movements, repos.stock.operation_time(), codes
        )
        return DocumentDetail.model_validate(doc)


async def identify(session, actor, doc_id, line_id, data):
    async with authorized(
        session,
        actor,
        Permission.OPERATE_STOCK,
        lock_point=True,
        lock_document_id=doc_id,
    ) as repos:
        doc = await get_inventory(repos, doc_id, data.revision)
        line = find_line(doc, line_id)
        if line.lot_id is not None or data.lot_id is None:
            reject("Уточнение доступно для неустановленной партии.", line_id)
        replacement = await new_line(repos, data.lot_id, line.product_id, data.reason)
        if any(other.lot_id == data.lot_id for other in doc.lines):
            reject("Эта партия уже включена в ведомость.", line_id)
        await repos.documents.identify_inventory_line(
            doc, line, replacement.lot_id, data.reason
        )
        return DocumentDetail.model_validate(doc)


async def count(session, actor, doc_id, line_id, data):
    async with authorized(
        session, actor, Permission.OPERATE_STOCK, lock_document_id=doc_id
    ) as repos:
        doc = await get_inventory(repos, doc_id, data.revision)
        line = find_line(doc, line_id)
        if line.count_started_at is None:
            reject("Сначала начните пересчет позиции.", line_id)
        product = (await repos.catalog.products_by_id({line.product_id}))[
            line.product_id
        ]
        codes = [parse_sgtin(raw) for raw in data.codes]
        if None in codes or len(set(codes)) != len(codes):
            reject("Коды должны быть распознаны и не повторяться.", line_id)
        if (product.marked and len(codes) != (data.quantity or 0)) or (
            not product.marked and codes
        ):
            reject("Коды не согласованы с количеством и видом товара.", line_id)
        if data.quantity is None and codes:
            reject("При пустом факте список кодов должен быть пуст.", line_id)
        await repos.documents.count_inventory_line(
            doc,
            line,
            data.quantity,
            data.reason,
            [
                LineCode(raw=raw, sgtin=code, result=ScanResult.OBSERVED)
                for raw, code in zip(data.codes, codes, strict=True)
            ],
        )
        return DocumentDetail.model_validate(doc)


async def close(session, actor, doc_id, revision):
    async with authorized(
        session,
        actor,
        Permission.OPERATE_STOCK,
        lock_point=True,
        lock_document_id=doc_id,
    ) as repos:
        doc = await get_document(repos.documents, doc_id)
        if doc.kind != "inventory":
            reject("Нужна ведомость инвентаризации.")
        if doc.status == "posted":
            return DocumentDetail.model_validate(doc)
        check_draft(doc, revision)
        zone = doc.operation["zone"]
        current = await repos.stock.inventory_snapshot(zone)
        new_lots = sorted(
            lot
            for lot, (quantity, _) in current.items()
            if quantity > 0 and lot not in {line.lot_id for line in doc.lines}
        )
        if new_lots:
            reject(f"Добавьте новые партии зоны {new_lots}.")
        changes = []
        for line in doc.lines:
            if (
                line.lot_id is None
                or line.count_started_at is None
                or line.actual_quantity is None
            ):
                reject("Есть незавершенная или неустановленная позиция.", line.id)
            if current.get(line.lot_id, (0, 0)) != (
                line.expected_quantity,
                line.counted_movements,
            ):
                changes.append(line.id)
        if changes:
            reject(
                f"Повторите старт и пересчет изменившихся строк {changes}.", changes[0]
            )
        adjustments = []
        for line in doc.lines:
            missing, extra = code_differences(line.scans)
            delta = line.actual_quantity - line.expected_quantity
            if (delta or missing or extra) and not line.reason:
                reject("Для расхождения требуется документальное основание.", line.id)
            if missing or extra:
                for code in missing:
                    adjustments.append(
                        CorrectionLine(
                            base_line_id=line.id,
                            lot_id=line.lot_id,
                            zone=zone,
                            delta=-1,
                            sgtin=code,
                        )
                    )
                for code in extra:
                    adjustments.append(
                        CorrectionLine(
                            base_line_id=line.id,
                            lot_id=line.lot_id,
                            zone=zone,
                            delta=1,
                            sgtin=code,
                        )
                    )
            elif delta:
                adjustments.append(
                    CorrectionLine(
                        base_line_id=line.id, lot_id=line.lot_id, zone=zone, delta=delta
                    )
                )
        correction_id = None
        if adjustments:
            correction = await repos.documents.create_operation(
                "correction", actor, str(uuid4()), base_id=doc.id
            )
            data = Correction(
                base_document_id=doc.id,
                reason="Расхождение по проверенной ведомости",
                lines=adjustments,
            )
            await repos.documents.save_operation(
                correction, data.model_dump(mode="json")
            )
            await apply(repos, correction, actor, data, inventory=True)
            correction_id = correction.id
        snapshot = dict(
            document_id=doc.id,
            kind=doc.kind,
            zone=zone,
            correction_id=correction_id,
            posted_at=repos.stock.operation_time().isoformat(),
            author=(await repos.users.by_id(actor)).name,
            lines=[
                dict(
                    line_id=line.id,
                    lot_id=line.lot_id,
                    name=line.source_name,
                    expected=line.expected_quantity,
                    actual=line.actual_quantity,
                    started_at=line.count_started_at.isoformat(),
                    codes=[
                        dict(result=scan.result, sgtin=scan.sgtin, raw=scan.raw)
                        for scan in line.scans
                    ],
                    reason=line.reason,
                )
                for line in doc.lines
            ],
        )
        await repos.documents.save_operation(
            doc, doc.operation | {"correction_id": correction_id}
        )
        await repos.documents.finish(doc, actor, snapshot, repos.stock.operation_time())
        return DocumentDetail.model_validate(doc)
