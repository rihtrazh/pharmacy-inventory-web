from fastapi import APIRouter

from app.core.schemas import CalendarDay, DbId, Offset, PageSize
from app.db.session import SessionDep
from app.documents import service
from app.documents.models import DocumentKind, DocumentState
from app.documents.schemas import (
    Cancel,
    DiscrepancyPrint,
    DocumentDetail,
    DocumentRead,
    ReceiptPrint,
)
from app.users.security import ActorId

router = APIRouter(prefix="/documents", tags=["Документы"])


@router.get("")
async def journal(
    session: SessionDep,
    actor: ActorId,
    offset: Offset = 0,
    limit: PageSize = 50,
    status: DocumentState | None = None,
    number: str | None = None,
    kind: DocumentKind | None = None,
    base_document_id: DbId | None = None,
    date_from: CalendarDay | None = None,
    date_to: CalendarDay | None = None,
) -> list[DocumentRead]:
    return await service.journal(
        session,
        actor,
        offset,
        limit,
        status,
        number,
        kind,
        base_document_id,
        date_from,
        date_to,
    )


@router.get("/{doc_id}")
async def detail(doc_id: DbId, session: SessionDep, actor: ActorId) -> DocumentDetail:
    return await service.detail(session, actor, doc_id)


@router.get("/{doc_id}/print")
async def print_receipt(
    doc_id: DbId, session: SessionDep, actor: ActorId
) -> ReceiptPrint | DiscrepancyPrint | dict:
    return await service.print_receipt(session, actor, doc_id)


@router.post("/{doc_id}/cancel")
async def cancel(
    doc_id: DbId, data: Cancel, session: SessionDep, actor: ActorId
) -> DocumentRead:
    return await service.cancel(session, actor, doc_id, data)
