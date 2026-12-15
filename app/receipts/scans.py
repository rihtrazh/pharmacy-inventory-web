from collections import Counter

from app.catalog.models import Product
from app.core.errors import AppError
from app.documents.models import DocumentLine, LineCode, ScanResult
from app.marking.codes import parse_sgtin
from app.receipts.schemas import LineCheck, Scan
from app.stock.models import ReceiptLot

type ParsedScan = tuple[Scan, str | None]


def parse_scans(
    lines: list[LineCheck],
) -> tuple[dict[int, list[ParsedScan]], Counter[str]]:
    parsed = {}
    physical = Counter()
    for line in lines:
        observations = []
        for scan in line.scans:
            code = parse_sgtin(scan.raw)
            observations.append((scan, code))
            if code is not None and scan.result != ScanResult.REPEAT:
                physical[code] += 1
        parsed[line.line_id] = observations
    return parsed, physical


def rejection_reason(
    code: str | None,
    product: Product | None,
    invoice_gtin: str | None,
    expected: set[str],
    physical: Counter[str],
) -> str | None:
    if code is None:
        return "Код не распознан."
    if physical[code] > 1:
        return "Один код на нескольких предъявленных пачках."
    gtin = code[:14]
    if not product or gtin != product.gtin or (invoice_gtin and gtin != invoice_gtin):
        return "GTIN не совпадает с фасовкой или накладной."
    if expected and code not in expected:
        return "Код отсутствует в списке накладной."
    return None


def check_scans(
    line: DocumentLine,
    product: Product | None,
    item: LineCheck,
    observations: list[ParsedScan],
    physical: Counter[str],
    lots: list[ReceiptLot],
) -> list[LineCode]:
    def invalid(message: str) -> AppError:
        return AppError("invalid_scans", message, f"lines.{line.number}.scans")

    if not (line.invoice_marking or (product and product.marked)):
        if observations:
            raise invalid("Сканы переданы для немаркированной строки.")
        return []
    if line.invoice_marking and item.accepted and (not product or not product.marked):
        raise invalid("Для маркированной строки требуется маркированная фасовка.")
    if (
        sum(scan.result != ScanResult.REPEAT for scan, _ in observations)
        != item.presented
    ):
        raise invalid("Каждой предъявленной пачке нужно отдельное наблюдение.")
    expected = set((line.invoice_marking or {}).get("sgtins", []))
    invoice_gtin = (line.invoice_marking or {}).get("gtin")
    seen = set()
    counts = [0] * len(lots)
    rows = []
    for scan, code in observations:
        lot = None
        reason = scan.reason
        if scan.result != ScanResult.ACCEPTED and scan.lot_index is not None:
            raise invalid("Партию можно указать только у принятой пачки.")
        if scan.result == ScanResult.REPEAT:
            if code is None or code not in seen:
                raise invalid(
                    "Повтор должен ссылаться на ранее считанную пачку этой строки."
                )
        else:
            seen.add(code)
            problem = rejection_reason(code, product, invoice_gtin, expected, physical)
            if scan.result == ScanResult.ACCEPTED:
                if problem or reason:
                    raise invalid(problem or "Принятая пачка содержит причину отказа.")
                index = (
                    0 if scan.lot_index is None and len(lots) == 1 else scan.lot_index
                )
                if index is None or index >= len(lots):
                    raise invalid("Укажите партию принятой пачки в массиве lots.")
                lot = lots[index]
                counts[index] += 1
            else:
                reason = reason or problem
                if not reason:
                    raise invalid("Укажите причину отказа от пачки.")
        rows.append(
            LineCode(
                raw=scan.raw, sgtin=code, result=scan.result, reason=reason, lot=lot
            )
        )
    if counts != [lot.accepted for lot in lots]:
        raise invalid("Принятые коды должны покрывать количество каждой партии.")
    return rows
