from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from app.catalog.models import ProductSeries
from app.documents.models import Document, DocumentLine
from app.stock.models import ReceiptLot, StockMovement


class ReportRepository:
    def __init__(self, session):
        self.session = session

    async def accounting(self, start, end):
        origin_line = aliased(DocumentLine)
        receipt = aliased(Document)
        basis = aliased(Document)
        query = (
            select(
                Document.id.label("document_id"),
                Document.kind,
                Document.posted_at,
                DocumentLine.id.label("line_id"),
                StockMovement.lot_id,
                receipt.id.label("receipt_id"),
                receipt.invoice_number,
                receipt.invoice_date,
                receipt.print_data.label("receipt_print"),
                origin_line.product_id,
                origin_line.unit_price,
                ProductSeries.number.label("series_number"),
                func.sum(StockMovement.delta).label("quantity"),
            )
            .join(DocumentLine, DocumentLine.document_id == Document.id)
            .join(StockMovement, StockMovement.line_id == DocumentLine.id)
            .join(ReceiptLot, ReceiptLot.id == StockMovement.lot_id)
            .join(origin_line, origin_line.id == ReceiptLot.receipt_line_id)
            .join(receipt, receipt.id == origin_line.document_id)
            .outerjoin(ProductSeries, ProductSeries.id == ReceiptLot.series_id)
            .outerjoin(basis, basis.id == Document.base_document_id)
            .where(
                Document.status == "posted",
                Document.posted_at >= start,
                (Document.kind == "receipt")
                | ((Document.kind == "correction") & (basis.kind == "receipt")),
            )
            .group_by(
                Document.id,
                DocumentLine.id,
                StockMovement.lot_id,
                receipt.id,
                origin_line.id,
                ProductSeries.number,
            )
            .order_by(
                Document.posted_at, Document.id, DocumentLine.id, StockMovement.lot_id
            )
        )
        if end is not None:
            query = query.where(Document.posted_at < end)
        return (await self.session.execute(query)).mappings().all()
