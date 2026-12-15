from datetime import date
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.documents.models import Document, DocumentKind, LineCode
from app.marking.models import MdlpMessage
from app.marking.schemas import Notification, ReceiptAnswer


class MarkingRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def by_external_id(self, external_id: str) -> MdlpMessage | None:
        return await self.session.scalar(
            select(MdlpMessage).where(
                MdlpMessage.kind == 601, MdlpMessage.external_id == external_id
            )
        )

    async def for_receipt(self, receipt_id: int) -> MdlpMessage | None:
        return await self.session.scalar(
            select(MdlpMessage).where(
                MdlpMessage.kind == 601, MdlpMessage.receipt_id == receipt_id
            )
        )

    async def create(self, data: Notification) -> MdlpMessage:
        msg = MdlpMessage(**data.model_dump())
        self.session.add(msg)
        await self.session.flush()
        return msg

    async def shipment_candidates(
        self, number: str, day: date, sender: str, recipient: str
    ):
        docs = list(
            await self.session.scalars(
                select(Document)
                .where(
                    Document.kind == DocumentKind.RECEIPT,
                    Document.invoice_number == number,
                    Document.invoice_date == day,
                    Document.sender_place == sender,
                    Document.recipient_place == recipient,
                )
                .order_by(Document.id)
                .with_for_update()
            )
        )
        messages = list(
            await self.session.scalars(
                select(MdlpMessage).where(
                    MdlpMessage.kind == 601,
                    MdlpMessage.invoice_number == number,
                    MdlpMessage.invoice_date == day,
                    MdlpMessage.sender_place == sender,
                    MdlpMessage.recipient_place == recipient,
                )
            )
        )
        return docs, messages

    async def link(self, msg: MdlpMessage, receipt_id: int | None) -> None:
        msg.receipt_id = receipt_id
        await self.session.flush()

    async def latest_attempt(self, doc_id: int) -> MdlpMessage | None:
        return await self.session.scalar(
            select(MdlpMessage)
            .where(MdlpMessage.kind == 701, MdlpMessage.receipt_id == doc_id)
            .order_by(MdlpMessage.id.desc())
            .limit(1)
        )

    async def by_attempt_key(self, key: UUID) -> MdlpMessage | None:
        return await self.session.scalar(
            select(MdlpMessage)
            .where(MdlpMessage.kind == 701, MdlpMessage.external_id == str(key))
            .execution_options(populate_existing=True)
        )

    async def create_attempt(
        self, notification: MdlpMessage, codes: list[str]
    ) -> MdlpMessage:
        msg = MdlpMessage(
            kind=701,
            external_id=str(uuid4()),
            receipt_id=notification.receipt_id,
            notification_id=notification.id,
            status="ready",
            sgtins=codes,
            sender_place=notification.recipient_place,
            recipient_place=notification.sender_place,
            invoice_number=notification.invoice_number,
            invoice_date=notification.invoice_date,
        )
        self.session.add(msg)
        await self.session.flush()
        return msg

    async def record_delivery(
        self, attempt: MdlpMessage, diagnostic: str | None
    ) -> None:
        attempt.diagnostic = diagnostic
        if diagnostic is None:
            attempt.status = "waiting"
        await self.session.flush()

    async def record_conflict(self, attempt: MdlpMessage, message: str) -> None:
        attempt.diagnostic = message
        await self.session.flush()

    async def record_answer(
        self, attempt: MdlpMessage, answer: ReceiptAnswer, scans: list[LineCode]
    ) -> None:
        attempt.status = answer.result
        attempt.answer = answer.model_dump(mode="json")
        attempt.diagnostic = None
        if answer.result == "confirmed":
            for scan in scans:
                scan.confirmation_id = attempt.id
        await self.session.flush()
