import logging

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.transactions import transaction
from app.documents.models import (
    Document,
    DocumentKind,
    DocumentState,
    LineCode,
    ScanResult,
)
from app.marking import transport
from app.marking.models import MdlpMessage
from app.marking.repository import MarkingRepository
from app.marking.schemas import Acceptance, Exchange, ReceiptAnswer
from app.users.permissions import Permission
from app.users.service import authorized


def accepted_scans(doc: Document) -> list[LineCode]:
    return [
        scan
        for line in doc.lines
        for scan in line.scans
        if scan.result == ScanResult.ACCEPTED
    ]


def attempt_state(msg: MdlpMessage) -> Exchange:
    return Exchange(
        status=msg.status,
        attempt_key=msg.external_id,
        answer=msg.answer,
        diagnostic=msg.diagnostic,
    )


async def exchange_state(repo: MarkingRepository, doc: Document) -> Exchange | None:
    if doc.kind != DocumentKind.RECEIPT or doc.status != DocumentState.POSTED:
        return None
    if attempt := await repo.latest_attempt(doc.id):
        return attempt_state(attempt)
    return Exchange(status="ready" if accepted_scans(doc) else "not_required")


async def send_701(session: AsyncSession, actor: int, doc_id: int) -> Exchange:
    async with authorized(
        session,
        actor,
        Permission.OPERATE_STOCK,
        lock_point=True,
        lock_document_id=doc_id,
    ) as repos:
        doc = await repos.documents.get(doc_id)
        if doc is None:
            raise AppError("document_not_found", "Документ не найден.")
        if doc.kind != DocumentKind.RECEIPT or doc.status != DocumentState.POSTED:
            raise AppError(
                "document_state",
                "701 можно отправить только по проведенному поступлению.",
            )
        codes = sorted(scan.sgtin for scan in accepted_scans(doc))
        if not codes:
            return Exchange(status="not_required")
        notification = await repos.marking.for_receipt(doc_id)
        if not notification:
            raise AppError(
                "mdlp_notification_required", "У поступления отсутствует 601."
            )
        attempt = await repos.marking.latest_attempt(doc_id)
        if attempt and attempt.status in ("waiting", "confirmed"):
            return attempt_state(attempt)
        retry = attempt is not None and attempt.status == "ready"
        if not retry:
            attempt = await repos.marking.create_attempt(notification, codes)
        payload = Acceptance(
            attempt_key=attempt.external_id,
            receipt_id=doc_id,
            notification_external_id=notification.external_id,
            sgtins=attempt.sgtins,
        )

    # The attempt is committed before the simulator can acknowledge it or call back.
    diagnostic = None
    try:
        await transport.deliver(payload, retry=retry)
    except (httpx.HTTPError, ValueError):
        diagnostic = (
            "Доставка 701 не подтверждена. Повтор проверит тот же ключ у имитатора."
        )
    async with transaction(session) as repos:
        await repos.stock.settings(lock=True)
        await repos.documents.lock_header(doc_id)
        attempt = await repos.marking.by_attempt_key(payload.attempt_key)
        if attempt.status == "ready":
            await repos.marking.record_delivery(attempt, diagnostic)
        return attempt_state(attempt)


async def apply_answer(session: AsyncSession, answer: ReceiptAnswer) -> Exchange:
    conflict = None
    async with transaction(session) as repos:
        await repos.stock.settings(lock=True)
        attempt = await repos.marking.by_attempt_key(answer.attempt_key)
        if attempt is None:
            logging.getLogger(__name__).warning(
                "Квитанция по неизвестному ключу 701 %s", answer.attempt_key
            )
            raise AppError("mdlp_conflict", "Ключ отправки 701 не найден.")
        doc = await repos.documents.get(attempt.receipt_id, lock=True)
        if attempt.answer == answer.model_dump(mode="json"):
            # A later conflicting delivery has its own diagnostic in the document card.
            return Exchange(
                status=attempt.status, attempt_key=answer.attempt_key, answer=answer
            )
        if (
            attempt.answer is not None
            or (await repos.marking.latest_attempt(doc.id)).id != attempt.id
        ):
            conflict = "Квитанция противоречит завершенной попытке."
        elif answer.sgtins is not None and sorted(answer.sgtins) != attempt.sgtins:
            conflict = "Состав квитанции отличается от отправленного 701."
        elif answer.items is not None and (
            sorted(item.sgtin for item in answer.items) != attempt.sgtins
            or any(item.result != answer.result for item in answer.items)
        ):
            conflict = "Поштучные результаты не согласованы с отправкой 701."
        else:
            scans = accepted_scans(doc)
            if sorted(scan.sgtin for scan in scans) != attempt.sgtins:
                conflict = "Принятые пачки поступления не совпадают с составом 701."
            else:
                await repos.marking.record_answer(attempt, answer, scans)
                return attempt_state(attempt)
        await repos.marking.record_conflict(attempt, conflict)
    raise AppError("mdlp_conflict", conflict)
