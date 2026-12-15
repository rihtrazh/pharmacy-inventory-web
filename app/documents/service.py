from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import dates
from app.core.errors import AppError
from app.core.money import line_amount
from app.documents.models import Document, DocumentKind, DocumentState
from app.documents.repository import DocumentRepository
from app.documents.schemas import (
    Cancel,
    DiscrepancyLine,
    DiscrepancyPrint,
    DocumentDetail,
    DocumentRead,
    LineRead,
    PrintedLine,
    ReceiptPrint,
)
from app.marking.exchange import exchange_state
from app.marking.repository import MarkingRepository
from app.marking.service import compare_observed
from app.users.permissions import Permission
from app.users.service import authorized


async def get_document(
    repo: DocumentRepository, doc_id: int, *, lock: bool = False
) -> Document:
    doc = await repo.get(doc_id, lock=lock)
    if doc is None:
        raise AppError("document_not_found", "Документ не найден.")
    return doc


def check_draft(doc: Document, revision: int) -> None:
    if doc.status != DocumentState.DRAFT:
        raise AppError("document_state", "Команда доступна для черновика.")
    if doc.revision != revision:
        raise AppError(
            "stale_revision", "Черновик изменился. Обновите карточку.", "revision"
        )


async def receipt_detail(marking: MarkingRepository, doc: Document) -> DocumentDetail:
    result = DocumentDetail.model_validate(doc)
    result.exchange = await exchange_state(marking, doc)
    if msg := await marking.for_receipt(doc.id):
        result.notification = compare_observed(msg, doc)
    return result


async def detail(session: AsyncSession, actor: int, doc_id: int) -> DocumentDetail:
    async with authorized(session, actor, Permission.VIEW_WAREHOUSE) as repos:
        doc = await get_document(repos.documents, doc_id)
        result = await receipt_detail(repos.marking, doc)
        if doc.kind == DocumentKind.DISCREPANCY:
            receipt = await get_document(repos.documents, doc.base_document_id)
            result.lines = [
                LineRead.model_validate(line) for line in receipt.lines if line.reason
            ]
        return result


async def journal(
    session: AsyncSession,
    actor: int,
    offset: int,
    limit: int,
    status: DocumentState | None,
    number: str | None,
    kind: DocumentKind | None,
    base_document_id: int | None,
    date_from=None,
    date_to=None,
) -> list[DocumentRead]:
    start, end = dates.local_period(date_from or date.min, date_to or date.max)
    async with authorized(session, actor, Permission.VIEW_WAREHOUSE) as repos:
        rows = await repos.documents.list_documents(
            offset, limit, status, number, kind, base_document_id, start, end
        )
        return [DocumentRead.model_validate(doc) for doc in rows]


async def print_receipt(
    session: AsyncSession, actor: int, doc_id: int
) -> ReceiptPrint | DiscrepancyPrint | dict:
    async with authorized(session, actor, Permission.VIEW_WAREHOUSE) as repos:
        doc = await get_document(repos.documents, doc_id)
        if doc.kind == DocumentKind.DISCREPANCY:
            receipt = await get_document(repos.documents, doc.base_document_id)
            msg = await repos.marking.for_receipt(receipt.id)
            return DiscrepancyPrint(
                notification=compare_observed(msg, receipt) if msg else None,
                document_id=doc.id,
                base_document_id=receipt.id,
                invoice_number=receipt.invoice_number,
                invoice_date=receipt.invoice_date,
                posted_at=doc.posted_at,
                supplier=receipt.print_data["supplier"],
                author=receipt.print_data["author"],
                lines=[
                    DiscrepancyLine(
                        base_line_id=line.id,
                        missing_sgtins=line.missing_sgtins,
                        scans=line.scans,
                        source_name=line.source_name,
                        external_code=line.external_code,
                        declared=line.declared,
                        presented=line.presented,
                        accepted=line.accepted,
                        reason=line.reason,
                    )
                    for line in receipt.lines
                    if line.reason
                ],
            )
        if doc.print_data is None:
            raise AppError("document_state", "Печать доступна после проведения.")
        if doc.kind != DocumentKind.RECEIPT:
            return doc.print_data
        lines = [
            PrintedLine(
                **doc.print_data["products"][str(line.product_id)],
                series=lot.series,
                accepted=lot.accepted,
                unit_price=line.unit_price,
                amount=line_amount(lot.accepted, line.unit_price),
            )
            for line in doc.lines
            for lot in line.lots
        ]
        return ReceiptPrint(
            document_id=doc.id,
            invoice_number=doc.invoice_number,
            invoice_date=doc.invoice_date,
            posted_at=doc.posted_at,
            supplier=doc.print_data["supplier"],
            author=doc.print_data["author"],
            lines=lines,
            total=sum((item.amount for item in lines), Decimal(0)),
        )


async def cancel(
    session: AsyncSession, actor: int, doc_id: int, data: Cancel
) -> DocumentRead:
    async with authorized(
        session, actor, Permission.OPERATE_STOCK, lock_document_id=doc_id
    ) as repos:
        doc = await get_document(repos.documents, doc_id)
        if doc.status == DocumentState.CANCELLED and doc.cancel_reason == data.reason:
            return DocumentRead.model_validate(doc)
        check_draft(doc, data.revision)
        await repos.documents.cancel(doc, actor, data.reason)
        return DocumentRead.model_validate(doc)
