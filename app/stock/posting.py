from collections import defaultdict

from app.core.errors import AppError
from app.stock.models import MarkedPack, ReceiptLot, StockMovement, Zone
from app.stock.repository import StockRepository


async def post_receipt_movements(
    stock: StockRepository, lots: list[ReceiptLot], codes_by_lot: dict[int, list[str]]
) -> None:
    first_lots = {}
    for lot in lots:
        if lot.accepted <= 0:
            raise AppError(
                "incomplete_checks", "Для проведения нужны принятые упаковки."
            )
        if lot.id in codes_by_lot:
            codes = codes_by_lot[lot.id]
            if len(codes) != lot.accepted:
                raise AppError(
                    "invalid_scans", "Количество принятых кодов расходится с партией."
                )
            for code in codes:
                if code in first_lots:
                    raise AppError(
                        "invalid_scans", "Пачка повторяется в принятом составе."
                    )
                first_lots[code] = lot.id
    packs = {}
    if first_lots:
        packs = await stock.packs_by_code(list(first_lots))
        if packs and await stock.occupied_pack_ids([p.id for p in packs.values()]):
            raise AppError(
                "pack_in_stock", "Одна из принимаемых пачек уже числится на складе."
            )
        new = [
            MarkedPack(sgtin=code, first_lot_id=lot_id)
            for code, lot_id in first_lots.items()
            if code not in packs
        ]
        await stock.add_packs(new)
        packs.update((p.sgtin, p) for p in new)
    entries = []
    for lot in lots:
        if lot.id in codes_by_lot:
            entries.extend(
                StockMovement(
                    line_id=lot.receipt_line_id,
                    lot_id=lot.id,
                    zone=Zone.MAIN,
                    pack_id=packs[code].id,
                    delta=1,
                )
                for code in codes_by_lot[lot.id]
            )
        else:
            entries.append(
                StockMovement(
                    line_id=lot.receipt_line_id,
                    lot_id=lot.id,
                    zone=Zone.MAIN,
                    delta=lot.accepted,
                )
            )
    await post_movements(stock, entries)


async def post_movements(stock, entries):
    existing = {
        (r["lot_id"], r["zone"], r["pack_id"]): r["quantity"]
        for r in await stock.stock_positions()
    }
    totals = defaultdict(int)
    for entry in entries:
        totals[entry.lot_id, entry.zone, entry.pack_id] += entry.delta
    pack_totals = defaultdict(int)
    for (_, _, pack_id), quantity in existing.items():
        if pack_id is not None:
            pack_totals[pack_id] += quantity
    for key, delta in totals.items():
        if key[2] is not None:
            pack_totals[key[2]] += delta
        final = existing.get(key, 0) + delta
        if final < 0 or (key[2] is not None and final > 1):
            raise AppError(
                "stock_operation", "Движение нарушает остаток партии или пачки."
            )
    if any(quantity not in (0, 1) for quantity in pack_totals.values()):
        raise AppError(
            "stock_operation", "Пачка должна находиться максимум в одном месте."
        )
    await stock.record_movements(entries)


async def validate_release(stock, row, line=None):
    if not row["fit"] or await stock.has_customer_return(row["lot_id"], row["pack_id"]):
        raise AppError(
            "stock_operation",
            "Выход в основную зону запрещен по сроку, подтверждению или истории возврата покупателя.",
            str(line) if line else None,
        )
