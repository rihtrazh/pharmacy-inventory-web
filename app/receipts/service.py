from datetime import UTC, date
from hashlib import sha256

from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Product, Tracking
from app.core import dates
from app.core.config import settings
from app.core.errors import AppError
from app.db.transactions import Repositories
from app.documents.models import (
    Document,
    DocumentKind,
    DocumentLine,
    DocumentState,
    ScanResult,
)
from app.documents.schemas import (
    DocumentDetail,
    DocumentRead,
)
from app.documents.service import check_draft, get_document, receipt_detail
from app.marking.service import compare_observed, match_shipment
from app.receipts.invoice import Invoice, parse_invoice
from app.receipts.scans import check_scans, parse_scans
from app.receipts.schemas import Allocation, Imported, ReceiptChecks
from app.stock.models import ReceiptLot
from app.stock.posting import post_receipt_movements
from app.users.permissions import Permission
from app.users.service import authorized


def imported(doc: Document, version: int) -> Imported:
    return Imported(
        **DocumentRead.model_validate(doc).model_dump(), file_version=version
    )


def check_receipt(doc: Document) -> None:
    if doc.kind != DocumentKind.RECEIPT:
        raise AppError("document_state", "Команда доступна для поступления.")


async def supplier_for(repos: Repositories, invoice: Invoice) -> int:
    point = await repos.stock.settings()
    if (
        invoice.recipient_place is not None
        and invoice.recipient_place != point.mdlp_recipient_id
        or invoice.recipient_inn is not None
        and invoice.recipient_inn != settings.warehouse_inn
    ):
        raise AppError(
            "wrong_recipient",
            "Реквизиты получателя не совпадают с настройками пункта.",
            "Получатель",
        )
    suppliers = await repos.catalog.invoice_suppliers(
        invoice.supplier_inn, invoice.sender_place
    )
    if len(suppliers) != 1:
        raise AppError(
            "unknown_supplier",
            "По реквизитам нужен один действующий поставщик.",
            "Поставщик",
        )
    return suppliers[0].id


async def store_file(
    repos: Repositories,
    doc: Document,
    invoice: Invoice,
    content: bytes,
    digest: str,
    actor: int,
) -> Imported:
    codes = await repos.catalog.codes(
        doc.supplier_id,
        {item.external_code for item in invoice.items if item.external_code},
    )
    lines = []
    for number, item in enumerate(invoice.items, 1):
        link = codes.get(item.external_code)
        lines.append(
            DocumentLine(
                number=number,
                product_id=link.product_id if link else None,
                external_code=item.external_code,
                source_name=item.source_name,
                manufacturer=item.manufacturer,
                declared=item.declared,
                unit_price=item.unit_price,
                invoice_series=item.series or None,
                invoice_marking=item.marking,
                scans=[],
                lots=[],
            )
        )
    await repos.documents.set_lines(doc, lines)
    version = await repos.invoices.save(doc.id, content, digest, actor)
    old_places = (doc.sender_place, doc.recipient_place)
    places = (
        (invoice.sender_place, invoice.recipient_place)
        if any(i.marking for i in invoice.items)
        else (None, None)
    )
    if places != old_places:
        previous = await repos.marking.for_receipt(doc.id)
        if previous:
            await repos.marking.link(previous, None)
        await repos.documents.set_shipment_places(doc, *places)
    if old_places != (None, None) or places != (None, None):
        point = await repos.stock.settings()
        for sender, recipient in dict.fromkeys((old_places, places)):
            if sender and recipient:
                await match_shipment(
                    repos.marking,
                    doc.invoice_number,
                    doc.invoice_date,
                    sender,
                    recipient,
                    point.mdlp_recipient_id,
                )
    return imported(doc, version)


async def import_invoice(session: AsyncSession, actor: int, content: bytes) -> Imported:
    digest = sha256(content).hexdigest()
    async with authorized(session, actor, Permission.OPERATE_STOCK) as repos:
        if found := await repos.invoices.by_hash(digest):
            return imported(*found)
    invoice = parse_invoice(content)
    async with authorized(
        session, actor, Permission.OPERATE_STOCK, lock_point=True
    ) as repos:
        # A concurrent importer may have committed between parsing and acquiring the lock.
        if found := await repos.invoices.by_hash(digest):
            return imported(*found)
        supplier = await supplier_for(repos, invoice)
        if await repos.documents.by_invoice(supplier, invoice.number, invoice.date):
            raise AppError(
                "invoice_conflict",
                "Реквизиты уже зарегистрированы. Для черновика используйте замену файла.",
            )
        doc = await repos.documents.create_receipt(
            supplier, invoice.number, invoice.date, actor
        )
        return await store_file(repos, doc, invoice, content, digest, actor)


async def replace_file(
    session: AsyncSession, actor: int, doc_id: int, revision: int, content: bytes
) -> Imported:
    async with authorized(session, actor, Permission.OPERATE_STOCK) as repos:
        doc = await get_document(repos.documents, doc_id)
        check_receipt(doc)
        check_draft(doc, revision)
    invoice = parse_invoice(content)
    digest = sha256(content).hexdigest()
    async with authorized(
        session, actor, Permission.OPERATE_STOCK, lock_point=True
    ) as repos:
        doc = await get_document(repos.documents, doc_id, lock=True)
        check_receipt(doc)
        check_draft(doc, revision)
        supplier = await supplier_for(repos, invoice)
        if (supplier, invoice.number, invoice.date) != (
            doc.supplier_id,
            doc.invoice_number,
            doc.invoice_date,
        ):
            raise AppError("invoice_conflict", "Файл относится к другой накладной.")
        if found := await repos.invoices.by_hash(digest):
            previous, version = found
            if previous.id != doc.id:
                raise AppError(
                    "invoice_conflict", "Файл зарегистрирован для другого поступления."
                )
            return imported(doc, version)
        return await store_file(repos, doc, invoice, content, digest, actor)


def validate_decision(
    declared: int, presented: int | None, accepted: int, reason: str | None
) -> None:
    if presented is None:
        raise AppError("incomplete_checks", "Завершите сверку всех строк накладной.")
    if accepted > min(declared, presented):
        raise AppError(
            "receipt_discrepancy",
            "Принятое количество превышает накладную или предъявленное количество.",
        )
    if declared != presented or accepted != presented:
        if not reason:
            raise AppError(
                "receipt_discrepancy", "Укажите причину расхождения.", "reason"
            )
    elif reason:
        raise AppError(
            "receipt_discrepancy",
            "Причина относится к строке с расхождением.",
            "reason",
        )


def validate_lots(
    line: DocumentLine,
    product: Product | None,
    allocations: list[Allocation],
    accepted: int,
    day: date,
) -> None:
    if sum(lot.accepted for lot in allocations) != accepted:
        raise AppError(
            "invalid_allocation",
            "Распределите по партиям ровно принятое количество.",
            "lots",
        )
    if not accepted:
        return
    if product is None or product.archived:
        raise AppError(
            "product_required", "Укажите действующую карточку фасовки.", "product_id"
        )
    needs_number = product.tracking in (Tracking.SERIES_EXPIRY, Tracking.MEDICINE)
    needs_expiry = product.tracking != Tracking.PLAIN
    expected = {
        (hint["number"] if needs_number else None, hint["expiry"])
        for hint in line.invoice_series or []
    }
    keys = set()
    for lot in allocations:
        if (lot.number is not None) != needs_number or (
            lot.expiry is not None
        ) != needs_expiry:
            raise AppError(
                "invalid_allocation",
                "Серия и срок должны соответствовать режиму учета.",
                "lots",
            )
        if lot.expiry is not None and lot.expiry < day:
            raise AppError(
                "invalid_allocation",
                "В принятых партиях есть просроченные упаковки.",
                "lots",
            )
        if (
            expected
            and needs_expiry
            and (lot.number, lot.expiry.isoformat()) not in expected
        ):
            raise AppError(
                "invalid_allocation",
                "Принятая партия не соответствует сериям или срокам накладной.",
                "lots",
            )
        key = lot.number if needs_number else lot.expiry
        if key in keys:
            raise AppError(
                "invalid_allocation", "Укажите каждую серию или срок один раз.", "lots"
            )
        keys.add(key)


async def save_checks(
    session: AsyncSession, actor: int, doc_id: int, data: ReceiptChecks
) -> DocumentDetail:
    async with authorized(
        session,
        actor,
        Permission.OPERATE_STOCK,
        lock_point=True,
        lock_document_id=doc_id,
    ) as repos:
        doc = await get_document(repos.documents, doc_id)
        check_receipt(doc)
        check_draft(doc, data.revision)
        submitted = {item.line_id: item for item in data.lines}
        if len(submitted) != len(data.lines) or submitted.keys() != {
            line.id for line in doc.lines
        }:
            raise AppError(
                "incomplete_checks",
                "Передайте все строки этой накладной по одному разу.",
                "lines",
            )
        codes = await repos.catalog.codes(
            doc.supplier_id,
            {line.external_code for line in doc.lines if line.external_code},
        )
        day = dates.warehouse_now().date()
        product_ids = {}
        for line in doc.lines:
            item = submitted[line.id]
            product_id = item.product_id or line.product_id
            if line.external_code:
                link = codes.get(line.external_code)
                product_id = link.product_id if link else None
                if item.product_id is not None and item.product_id != product_id:
                    raise AppError(
                        "product_required",
                        "Сопоставьте код поставщика с нужной фасовкой.",
                        "product_id",
                    )
            product_ids[line.id] = product_id

        products = await repos.catalog.products_by_id(
            {i for i in product_ids.values() if i is not None}
        )
        parsed, physical = parse_scans(data.lines)
        await repos.documents.clear_allocations(doc)
        for line in doc.lines:
            item = submitted[line.id]
            product_id = product_ids[line.id]
            product = products.get(product_id)
            if product_id is not None and product is None:
                raise AppError(
                    "product_required", "Указанная карточка не найдена.", "product_id"
                )
            validate_decision(line.declared, item.presented, item.accepted, item.reason)
            allocations = item.lots
            if allocations is None:
                allocations = (
                    [Allocation(accepted=item.accepted)] if item.accepted else []
                )
            if product and product.marked and item.accepted and not item.scans:
                raise AppError(
                    "invalid_scans",
                    "Для приемки маркированных пачек нужны сканы.",
                    "scans",
                )
            validate_lots(line, product, allocations, item.accepted, day)
            lots = []
            for entry in allocations:
                series = None
                if entry.expiry is not None:
                    series = await repos.catalog.resolve_series(
                        product_id, entry.number, entry.expiry
                    )
                lots.append(ReceiptLot(series=series, accepted=entry.accepted))
            scans = check_scans(line, product, item, parsed[line.id], physical, lots)
            repos.documents.save_line_check(
                line, product_id, item.presented, item.reason, lots, scans
            )
        await repos.documents.complete_checks(doc)
        return await receipt_detail(repos.marking, doc)


async def post(
    session: AsyncSession, actor: int, doc_id: int, revision: int
) -> DocumentRead:
    async with authorized(
        session, actor, Permission.OPERATE_STOCK, lock_point=True
    ) as repos:
        doc = await get_document(repos.documents, doc_id, lock=True)
        check_receipt(doc)
        if doc.status == DocumentState.POSTED:
            return DocumentRead.model_validate(doc)
        check_draft(doc, revision)
        products = await repos.catalog.products_by_id(
            {line.product_id for line in doc.lines if line.product_id}
        )
        lots = []
        product_names = {}
        codes_by_lot = {}
        posted_at = dates.warehouse_now()
        day = posted_at.date()
        for line in doc.lines:
            accepted = line.accepted or 0
            validate_decision(line.declared, line.presented, accepted, line.reason)
            product = products.get(line.product_id)
            if accepted and (line.invoice_marking or (product and product.marked)):
                if not product or not product.marked or not product.gtin:
                    raise AppError(
                        "invalid_scans", "Маркированные пачки требуют фасовку с GTIN."
                    )
                line_codes = {lot.id: [] for lot in line.lots}
                for scan in line.scans:
                    if scan.result == ScanResult.ACCEPTED:
                        if (
                            scan.lot_id not in line_codes
                            or scan.sgtin[:14] != product.gtin
                        ):
                            raise AppError(
                                "invalid_scans",
                                "Проверьте партию и GTIN принятой пачки.",
                            )
                        line_codes[scan.lot_id].append(scan.sgtin)
                codes_by_lot.update(line_codes)
            allocations = []
            for lot in line.lots:
                series = lot.series
                if series is not None and series.product_id != line.product_id:
                    raise AppError(
                        "invalid_allocation", "Серия относится к другому товару."
                    )
                allocations.append(
                    Allocation(
                        number=series.number if series else None,
                        expiry=series.expiry if series else None,
                        accepted=lot.accepted,
                    )
                )
            validate_lots(line, product, allocations, accepted, day)
            lots.extend(line.lots)
            if product:
                product_names[str(product.id)] = {
                    "name": product.name,
                    "packaging": product.packaging,
                }
        supplier = await repos.catalog.supplier(doc.supplier_id)
        if supplier.archived:
            raise AppError("unknown_supplier", "Поставщик архивирован.", "supplier_id")
        author = await repos.users.by_id(actor)
        snapshot = {
            "author": author.name,
            "supplier": supplier.name,
            "products": product_names,
        }
        notification = None
        if codes_by_lot:
            if doc.sender_place and doc.recipient_place:
                point = await repos.stock.settings()
                state = await match_shipment(
                    repos.marking,
                    doc.invoice_number,
                    doc.invoice_date,
                    doc.sender_place,
                    doc.recipient_place,
                    point.mdlp_recipient_id,
                )
                if state == "ambiguous":
                    raise AppError(
                        "mdlp_conflict",
                        "Уведомление 601 нельзя однозначно связать с поступлением.",
                    )
                notification = await repos.marking.for_receipt(doc.id)
            if notification is None:
                raise AppError(
                    "mdlp_notification_required",
                    "Для проведения требуется соответствующее уведомление 601.",
                )
            expected = set(notification.sgtins)
            if any(
                code not in expected
                for codes in codes_by_lot.values()
                for code in codes
            ):
                raise AppError(
                    "mdlp_codes_mismatch",
                    "Среди принятых пачек есть код вне состава 601.",
                )
        has_discrepancy = any(line.reason for line in doc.lines)
        if notification and not has_discrepancy:
            differences = compare_observed(notification, doc)
            if differences.missing_sgtins or differences.unexpected_sgtins:
                raise AppError(
                    "mdlp_codes_mismatch",
                    "Состав 601 расходится с полной приемкой. Уточните отгрузку.",
                )
        await post_receipt_movements(repos.stock, lots, codes_by_lot)
        await repos.documents.finish(doc, actor, snapshot, posted_at.astimezone(UTC))
        if has_discrepancy:
            await repos.documents.create_discrepancy(doc)
        return DocumentRead.model_validate(doc)
