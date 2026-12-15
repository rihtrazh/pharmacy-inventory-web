from datetime import UTC

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.cash.models import CashEvent, CashStatus
from app.cash.schemas import Check
from app.core import dates


class CashRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def register(self, check: Check, payload: dict) -> CashEvent:
        statement = (
            insert(CashEvent)
            .values(
                external_id=check.id,
                type=check.type,
                sale_id=check.sale_id,
                payload=payload,
            )
            .on_conflict_do_nothing(index_elements=[CashEvent.external_id])
            .returning(CashEvent)
        )
        event = await self.session.scalar(statement)
        if event is None:
            event = (
                await self.session.scalars(
                    select(CashEvent).where(CashEvent.external_id == check.id)
                )
            ).one()
        return event

    async def get(self, event_id: int, *, lock: bool = False):
        query = select(CashEvent).where(CashEvent.id == event_id)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return await self.session.scalar(query)

    async def list_events(self, offset: int, limit: int):
        return await self.session.scalars(
            select(CashEvent).order_by(CashEvent.id.desc()).offset(offset).limit(limit)
        )

    async def record_check(
        self, event: CashEvent, reason: str | None, line: int | None, actor: int | None
    ):
        event.status = CashStatus.REVIEW if reason else CashStatus.RECEIVED
        event.reason, event.problem_line = reason, line
        if actor is not None:
            event.retried_by, event.retried_at = (
                actor,
                dates.warehouse_now().astimezone(UTC),
            )
        await self.session.flush()

    async def by_external_id(self, external_id):
        return await self.session.scalar(
            select(CashEvent).where(CashEvent.external_id == external_id)
        )

    async def posted(self, event, document_id, actor):
        await self.record_check(event, None, None, actor)
        event.status = CashStatus.POSTED
        event.document_id = document_id
        await self.session.flush()
