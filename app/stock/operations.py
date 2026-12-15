from datetime import UTC
from decimal import Decimal
from uuid import uuid4

from pydantic import ValidationError

from app.core.errors import AppError
from app.core.money import line_amount
from app.documents.models import DocumentLine
from app.documents.schemas import DocumentDetail
from app.documents.service import check_draft, get_document
from app.stock.models import StockMovement
from app.stock.posting import post_movements, validate_release
from app.users.permissions import Permission
from app.users.service import authorized

MANUAL_KINDS = {"transfer", "write_off", "supplier_return", "correction"}


def reject(message, line=None):
    raise AppError("stock_operation", message, str(line) if line else None)


def take(rows, quantity, codes, *, marked, line):
    if (
        marked != bool(codes)
        or (marked and len(codes) != quantity)
        or len(set(codes)) != len(codes)
    ):
        reject("Количество и коды пачек не согласованы.", line)
    wanted = set(codes)
    selected = []
    remaining = quantity
    for row in rows:
        if remaining == 0:
            break
        if marked and row["sgtin"] not in wanted:
            continue
        count = min(row["quantity"], remaining)
        if count:
            row["quantity"] -= count
            remaining -= count
            selected.append((row, count))
    if remaining:
        reject("Недостаточно подходящих упаковок.", line)
    return selected


async def finish_operation(repos, doc, actor, allocations, reason=None):
    """Allocations are (product, quantity, reason, [(lot, zone, pack, delta, base)])."""
    products = await repos.catalog.products_by_id({a[0] for a in allocations})
    lines, entries, printed = [], [], []
    for index, (product_id, quantity, explanation, _movements) in enumerate(
        allocations, 1
    ):
        product = products[product_id]
        line = DocumentLine(
            number=index,
            product_id=product_id,
            declared=quantity,
            source_name=product.name,
            manufacturer=product.manufacturer,
            unit_price=0,
            reason=explanation,
            lots=[],
            scans=[],
        )
        lines.append(line)
    await repos.documents.set_lines(doc, lines)
    for line, allocation in zip(lines, allocations, strict=True):
        for lot_id, zone, pack_id, delta, base in allocation[3]:
            origin = await repos.stock.lot_origin(lot_id)
            _, source, receipt = origin
            entries.append(
                StockMovement(
                    line_id=line.id,
                    lot_id=lot_id,
                    zone=zone,
                    pack_id=pack_id,
                    delta=delta,
                    base_movement_id=base,
                )
            )
            printed.append(
                dict(
                    line_id=line.id,
                    product_id=line.product_id,
                    name=line.source_name,
                    packaging=products[line.product_id].packaging,
                    series=origin[0].series.number if origin[0].series else None,
                    expiry=str(origin[0].series.expiry) if origin[0].series else None,
                    supplier=receipt.print_data["supplier"],
                    quantity=delta,
                    lot_id=lot_id,
                    zone=zone,
                    pack_id=pack_id,
                    base_movement_id=base,
                    receipt_id=receipt.id,
                    supplier_id=receipt.supplier_id,
                    unit_price=str(source.unit_price),
                    reason=line.reason,
                )
            )
            await repos.documents.set_line_price(line, source.unit_price)
    await post_movements(repos.stock, entries)
    # Round once per document line, lot and zone, including marked unit movements.
    grouped = {}
    for row in printed:
        key = (row["line_id"], row["lot_id"], row["zone"])
        if key not in grouped:
            grouped[key] = {
                k: row[k] for k in ("line_id", "lot_id", "zone", "unit_price")
            } | {"quantity": 0}
        grouped[key]["quantity"] += row["quantity"]
    for row in grouped.values():
        row["amount"] = str(line_amount(row["quantity"], Decimal(row["unit_price"])))
    snapshot = dict(
        amounts=list(grouped.values()),
        total=str(
            sum((Decimal(row["amount"]) for row in grouped.values()), Decimal("0.00"))
        ),
        document_id=doc.id,
        kind=doc.kind,
        base_document_id=doc.base_document_id,
        reason=reason,
        lines=printed,
        author=(await repos.users.by_id(actor)).name if actor else "Имитатор Эвотор",
        posted_at=repos.stock.operation_time().isoformat(),
    )
    await repos.documents.finish(
        doc, actor, snapshot, repos.stock.operation_time().astimezone(UTC)
    )


async def create(session, actor, kind, data):
    async with authorized(session, actor, Permission.OPERATE_STOCK) as repos:
        if kind == "supplier_return":
            receipt = await get_document(repos.documents, data.receipt_id)
            if receipt.kind != "receipt" or receipt.status != "posted":
                reject("Основанием должен быть проведенный приход.")
        doc = await repos.documents.create_operation(
            kind,
            actor,
            str(uuid4()),
            data.model_dump(mode="json"),
            getattr(data, "receipt_id", None),
        )
        return DocumentDetail.model_validate(doc)


async def update(session, actor, doc_id, data):
    async with authorized(
        session, actor, Permission.OPERATE_STOCK, lock_document_id=doc_id
    ) as repos:
        doc = await get_document(repos.documents, doc_id)
        if doc.kind not in MANUAL_KINDS:
            reject("Этот вид документа изменяется своей командой.")
        check_draft(doc, data.revision)
        from app.stock.operation_schemas import operation_schema

        try:
            operation = operation_schema(doc.kind).model_validate(data.operation)
        except ValidationError:
            raise AppError(
                "invalid_allocation", "Проверьте строки, зоны и основание операции."
            ) from None
        if (
            getattr(
                operation, "base_document_id", getattr(operation, "receipt_id", None)
            )
            != doc.base_document_id
        ):
            reject("Основание возврата поставщику изменить нельзя.")
        await repos.documents.save_operation(doc, operation.model_dump(mode="json"))
        return DocumentDetail.model_validate(doc)


async def post(session, actor, doc_id, revision):
    from app.stock.operation_schemas import operation_schema

    async with authorized(
        session,
        actor,
        Permission.OPERATE_STOCK,
        lock_point=True,
        lock_document_id=doc_id,
    ) as repos:
        doc = await get_document(repos.documents, doc_id)
        if doc.kind not in MANUAL_KINDS:
            reject("Для этого вида документа используется другая команда проведения.")
        if doc.status == "posted":
            return DocumentDetail.model_validate(doc)
        check_draft(doc, revision)
        data = operation_schema(doc.kind).model_validate(doc.operation)
        if doc.kind == "correction":
            from app.stock.corrections import apply

            await apply(repos, doc, actor, data)
            return DocumentDetail.model_validate(doc)
        rows = await repos.stock.stock_positions()
        allocations = []
        for index, item in enumerate(data.lines, 1):
            origin = await repos.stock.lot_origin(item.lot_id)
            if origin is None or origin[2].status != "posted":
                reject("Приходная партия не найдена.", index)
            _, source, receipt = origin
            if doc.kind == "supplier_return" and receipt.id != data.receipt_id:
                reject("Партия принадлежит другому поступлению.", index)
            product = (await repos.catalog.products_by_id({source.product_id}))[
                source.product_id
            ]
            choices = [
                r
                for r in rows
                if r["lot_id"] == item.lot_id and r["zone"] == data.from_zone
            ]
            selected = take(
                choices, item.quantity, item.sgtins, marked=product.marked, line=index
            )
            moves = []
            for row, count in selected:
                if doc.kind == "transfer" and data.to_zone == "main":
                    await validate_release(repos.stock, row, index)
                moves.append(
                    (item.lot_id, data.from_zone, row["pack_id"], -count, None)
                )
                if doc.kind == "transfer":
                    moves.append(
                        (item.lot_id, data.to_zone, row["pack_id"], count, None)
                    )
            allocations.append((source.product_id, item.quantity, data.reason, moves))
        await finish_operation(repos, doc, actor, allocations, data.reason)
        return DocumentDetail.model_validate(doc)
