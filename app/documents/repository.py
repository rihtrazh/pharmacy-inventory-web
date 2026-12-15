from datetime import UTC, date, datetime

from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.documents.models import (
    Document,
    DocumentKind,
    DocumentLine,
    DocumentState,
    LineCode,
    ScanResult,
)
from app.stock.models import ReceiptLot


class DocumentRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def lock_header(self, doc_id: int, *, shared: bool = False) -> None:
        await self.session.execute(
            select(Document.id)
            .where(Document.id == doc_id)
            .with_for_update(read=shared)
        )

    async def get(self, doc_id: int, *, lock: bool = False) -> Document | None:
        # Keep the header, allocations and separately loaded scans at the same revision.
        await self.lock_header(doc_id, shared=not lock)
        query = (
            select(Document)
            .where(Document.id == doc_id)
            .options(
                joinedload(Document.lines).joinedload(DocumentLine.lots),
                joinedload(Document.lines).selectinload(DocumentLine.scans),
            )
            .execution_options(populate_existing=True)
        )
        return (await self.session.scalars(query)).unique().one_or_none()

    async def list_documents(
        self,
        offset: int,
        limit: int,
        status: DocumentState | None,
        number: str | None,
        kind: DocumentKind | None,
        base_document_id: int | None,
        start=None,
        end=None,
    ) -> list[Document]:
        query = select(Document)
        timestamp = func.coalesce(Document.posted_at, Document.created_at)
        if start is not None:
            query = query.where(timestamp >= start)
        if end is not None:
            query = query.where(timestamp < end)
        if kind is not None:
            query = query.where(Document.kind == kind)
        if base_document_id is not None:
            query = query.where(Document.base_document_id == base_document_id)
        if status is not None:
            query = query.where(Document.status == status)
        if number is not None:
            query = query.where(
                or_(
                    Document.invoice_number.contains(number, autoescape=True),
                    cast(Document.id, String) == number,
                )
            )
        return list(
            await self.session.scalars(
                query.order_by(Document.id.desc()).offset(offset).limit(limit)
            )
        )

    async def by_invoice(
        self, supplier: int, number: str, day: date
    ) -> Document | None:
        return await self.session.scalar(
            select(Document).where(
                Document.kind == DocumentKind.RECEIPT,
                Document.supplier_id == supplier,
                Document.invoice_number == number,
                Document.invoice_date == day,
            )
        )

    async def create_receipt(
        self, supplier: int, number: str, day: date, actor: int
    ) -> Document:
        doc = Document(
            supplier_id=supplier,
            invoice_number=number,
            invoice_date=day,
            created_by=actor,
            lines=[],
        )
        self.session.add(doc)
        await self.session.flush()
        return doc

    async def set_lines(self, doc: Document, lines: list[DocumentLine]) -> None:
        if doc.lines:
            doc.lines.clear()
            await self.session.flush()
            doc.revision += 1
        doc.lines.extend(lines)
        await self.session.flush()

    async def set_shipment_places(
        self, doc: Document, sender: str | None, recipient: str | None
    ) -> None:
        doc.sender_place, doc.recipient_place = sender, recipient
        await self.session.flush()

    async def clear_allocations(self, doc: Document) -> None:
        for line in doc.lines:
            line.scans.clear()
            line.lots.clear()
        await self.session.flush()

    def save_line_check(
        self,
        line: DocumentLine,
        product_id: int | None,
        presented: int,
        reason: str | None,
        lots: list[ReceiptLot],
        scans: list[LineCode],
    ) -> None:
        line.product_id = product_id
        line.presented = presented
        line.reason = reason
        line.lots.extend(lots)
        line.scans.extend(scans)

    async def complete_checks(self, doc: Document) -> None:
        doc.revision += 1
        await self.session.flush()

    async def create_discrepancy(self, receipt: Document) -> None:
        self.session.add(
            Document(
                kind=DocumentKind.DISCREPANCY,
                base_document_id=receipt.id,
                supplier_id=receipt.supplier_id,
                invoice_number=receipt.invoice_number,
                invoice_date=receipt.invoice_date,
                status=DocumentState.POSTED,
                created_by=receipt.posted_by,
                created_at=receipt.posted_at,
                posted_by=receipt.posted_by,
                posted_at=receipt.posted_at,
            )
        )
        await self.session.flush()

    async def finish(
        self, doc: Document, actor: int, snapshot: dict, posted_at: datetime
    ) -> None:
        doc.status = DocumentState.POSTED
        doc.posted_by, doc.posted_at = actor, posted_at
        doc.print_data = snapshot
        doc.revision += 1
        await self.session.flush()

    async def cancel(self, doc: Document, actor: int, reason: str) -> None:
        doc.status = DocumentState.CANCELLED
        doc.cancelled_by, doc.cancelled_at = actor, datetime.now(UTC)
        doc.cancel_reason = reason
        doc.revision += 1
        await self.session.flush()

    async def create_operation(self, kind, actor, number, operation=None, base_id=None):
        from app.core import dates

        doc = Document(
            kind=kind,
            created_by=actor,
            invoice_number=number,
            invoice_date=dates.warehouse_now().date(),
            operation=operation,
            base_document_id=base_id,
            lines=[],
        )
        self.session.add(doc)
        await self.session.flush()
        return doc

    async def save_operation(self, doc, operation):
        doc.operation = operation
        doc.revision += 1
        await self.session.flush()

    async def set_line_price(self, line, price):
        line.unit_price = price
        await self.session.flush()

    async def set_line_basis(self, line, lot_id, base_line_id, scans):
        line.lot_id, line.base_line_id = lot_id, base_line_id
        line.scans.extend(scans)
        await self.session.flush()

    async def line(self, line_id):
        return await self.session.get(DocumentLine, line_id)

    async def append_inventory_line(self, doc, line):
        line.number = len(doc.lines) + 1
        doc.lines.append(line)
        await self.session.flush()

    async def start_inventory_line(self, doc, line, quantity, movements, now, codes):
        line.count_started_at = now
        line.expected_quantity, line.counted_movements = quantity, movements
        line.actual_quantity = None
        line.reason = None
        line.scans.clear()
        line.scans.extend(
            LineCode(raw=code, sgtin=code, result=ScanResult.EXPECTED) for code in codes
        )
        await self.complete_checks(doc)

    async def count_inventory_line(self, doc, line, quantity, reason, scans):
        line.actual_quantity, line.reason = quantity, reason
        line.scans[:] = [
            scan for scan in line.scans if scan.result == ScanResult.EXPECTED
        ]
        line.scans.extend(scans)
        await self.complete_checks(doc)

    async def identify_inventory_line(self, doc, line, lot_id, reason):
        line.lot_id, line.reason = lot_id, reason
        await self.complete_checks(doc)
