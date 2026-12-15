from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.transactions import transaction
from app.documents.models import Document, DocumentState
from app.marking.models import MdlpMessage
from app.marking.repository import MarkingRepository
from app.marking.schemas import (
    MatchStatus,
    Notification,
    NotificationCheck,
    NotificationResult,
)


async def match_shipment(
    repo: MarkingRepository,
    number: str,
    day: date,
    sender: str,
    recipient: str,
    point_recipient: str | None,
) -> MatchStatus:
    # All callers hold the point lock. A posted receipt keeps its original notification.
    docs, messages = await repo.shipment_candidates(number, day, sender, recipient)
    drafts = {doc.id for doc in docs if doc.status == DocumentState.DRAFT}
    if recipient != point_recipient:
        status = "wrong_recipient"
    elif len(messages) > 1 or len(docs) > 1:
        status = "ambiguous"
    elif not docs:
        status = "waiting_xml"
    elif not drafts:
        status = "closed"
    else:
        status = "matched"
    for msg in messages:
        if msg.receipt_id is not None and msg.receipt_id not in drafts:
            continue
        target = docs[0].id if status == "matched" else None
        if msg.receipt_id != target:
            await repo.link(msg, target)
    return status


async def receive(session: AsyncSession, data: Notification) -> NotificationResult:
    async with transaction(session) as repos:
        point = await repos.stock.settings(lock=True)
        msg = await repos.marking.by_external_id(data.external_id)
        if msg is None:
            msg = await repos.marking.create(data)
        elif (
            msg.sender_place,
            msg.recipient_place,
            msg.invoice_number,
            msg.invoice_date,
            set(msg.sgtins),
        ) != (
            data.sender_place,
            data.recipient_place,
            data.invoice_number,
            data.invoice_date,
            set(data.sgtins),
        ):
            raise AppError(
                "mdlp_conflict", "Под этим внешним ID уже сохранено другое уведомление."
            )
        status = await match_shipment(
            repos.marking,
            msg.invoice_number,
            msg.invoice_date,
            msg.sender_place,
            msg.recipient_place,
            point.mdlp_recipient_id,
        )
        return NotificationResult(
            id=msg.id,
            external_id=msg.external_id,
            receipt_id=msg.receipt_id,
            sgtins=msg.sgtins,
            status="matched" if msg.receipt_id else status,
        )


def compare_observed(msg: MdlpMessage, doc: Document) -> NotificationCheck:
    missing, unexpected = [], []
    if all(line.presented is not None for line in doc.lines):
        observed = {
            scan.sgtin for line in doc.lines for scan in line.scans if scan.sgtin
        }
        expected = set(msg.sgtins)
        missing = sorted(expected - observed)
        unexpected = sorted(observed - expected)
    return NotificationCheck(
        id=msg.id,
        external_id=msg.external_id,
        receipt_id=msg.receipt_id,
        sgtins=msg.sgtins,
        missing_sgtins=missing,
        unexpected_sgtins=unexpected,
    )
