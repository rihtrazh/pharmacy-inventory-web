from app.cash.models import CashEvent, CashStatus, CheckType
from app.cash.schemas import Check, ReturnCandidate, ReturnOptions
from app.db.transactions import Repositories


async def return_options(repos: Repositories, event: CashEvent) -> list[ReturnOptions]:
    if event.type != CheckType.PAYBACK or event.status == CashStatus.POSTED:
        return []
    sale = await repos.cash.by_external_id(event.sale_id)
    if sale is None or sale.status != CashStatus.POSTED or sale.type != CheckType.SELL:
        return []
    check = Check.model_validate(event.payload)
    codes = await repos.catalog.codes(None, {line.product_code for line in check.lines})
    products = await repos.catalog.products_by_id(
        {c.product_id for c in codes.values()}
    )
    movements = await repos.stock.sale_movements(sale.document_id)
    returned = await repos.stock.returned_quantities([m.id for m, _, _ in movements])
    lots = await repos.stock.return_lot_details({m.lot_id for m, _, _ in movements})
    grouped: dict[int, dict[tuple[int, int], ReturnCandidate]] = {}
    for movement, product_id, _ in movements:
        candidates = grouped.setdefault(product_id, {})
        key = (movement.line_id, movement.lot_id)
        if key not in candidates:
            lot = lots[movement.lot_id]
            candidates[key] = ReturnCandidate(
                sale_line_id=movement.line_id,
                lot_id=movement.lot_id,
                series=lot.series,
                expiry=lot.expiry,
                receipt_id=lot.receipt_id,
                sold=0,
                returned=0,
                remaining=0,
            )
        candidate = candidates[key]
        candidate.sold -= movement.delta
        candidate.returned += returned.get(movement.id, 0)
        candidate.remaining += -movement.delta - returned.get(movement.id, 0)
    result = []
    for index, line in enumerate(check.lines, 1):
        code = codes.get(line.product_code)
        if code is None or products[code.product_id].marked:
            continue
        result.append(
            ReturnOptions(
                line=index,
                product_id=code.product_id,
                sale_document_id=sale.document_id,
                candidates=[
                    c
                    for c in grouped.get(code.product_id, {}).values()
                    if c.remaining > 0
                ],
            )
        )
    return result
