from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.core.config import settings
from app.core.errors import AppError
from app.core.schemas import DbId
from app.db.session import SessionDep
from app.documents.schemas import DocumentDetail, DocumentRead, Revision
from app.marking import exchange
from app.marking.schemas import Exchange
from app.receipts import service
from app.receipts.schemas import Imported, ReceiptChecks
from app.users.security import ActorId

router = APIRouter(prefix="/receipts", tags=["Поступления"])
_XML_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "application/xml": {"schema": {"type": "string", "format": "binary"}}
        },
    }
}


async def read_xml(request: Request) -> bytes:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() not in {
        "application/xml",
        "text/xml",
    }:
        raise AppError(
            "xml_content_type", "Передайте файл с Content-Type: application/xml."
        )
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > settings.invoice_max_bytes:
            raise AppError("invoice_too_large", "Превышен допустимый размер накладной.")
        content.extend(chunk)
    return bytes(content)


@router.post("/import", openapi_extra=_XML_BODY)
async def import_invoice(
    request: Request, session: SessionDep, actor: ActorId
) -> Imported:
    return await service.import_invoice(session, actor, await read_xml(request))


@router.post("/{doc_id}/replace-file", openapi_extra=_XML_BODY)
async def replace_file(
    doc_id: DbId,
    revision: Annotated[int, Query(gt=0)],
    request: Request,
    session: SessionDep,
    actor: ActorId,
) -> Imported:
    return await service.replace_file(
        session, actor, doc_id, revision, await read_xml(request)
    )


@router.put("/{doc_id}/checks")
async def checks(
    doc_id: DbId, data: ReceiptChecks, session: SessionDep, actor: ActorId
) -> DocumentDetail:
    return await service.save_checks(session, actor, doc_id, data)


@router.post("/{doc_id}/post")
async def post(
    doc_id: DbId, data: Revision, session: SessionDep, actor: ActorId
) -> DocumentRead:
    return await service.post(session, actor, doc_id, data.revision)


@router.post("/{doc_id}/send-701")
async def send_701(doc_id: DbId, session: SessionDep, actor: ActorId) -> Exchange:
    return await exchange.send_701(session, actor, doc_id)
