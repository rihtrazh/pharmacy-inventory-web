from sqlalchemy.ext.asyncio import AsyncSession

from app.cash.models import CashStatus
from app.cash.schemas import Check, EventDetail, EventRead
from app.core.errors import AppError
from app.db.transactions import Repositories, transaction
from app.users.permissions import Permission
from app.users.service import authorized


async def get_event(repos: Repositories, event_id: int, *, lock: bool = False):
    event = await repos.cash.get(event_id, lock=lock)
    if event is None:
        raise AppError("cash_event_not_found", "Кассовое событие не найдено.")
    return event


async def process(
    repos: Repositories, event_id: int, actor: int | None = None, choices=None
) -> EventRead:
    event = await get_event(repos, event_id, lock=True)
    if event.status == CashStatus.POSTED or (
        event.status == CashStatus.REVIEW and actor is None
    ):
        return EventRead.model_validate(event)
    from app.cash.posting import post_check

    # Roll back all document writes while retaining the point lock and input event.
    try:
        async with repos.cash.session.begin_nested():
            doc = await post_check(repos, event, actor, choices or [])
            await repos.cash.posted(event, doc.id, actor)
    except AppError as exc:
        event = await get_event(repos, event_id, lock=True)
        await repos.cash.record_check(
            event, str(exc), int(exc.field) if exc.field else None, actor
        )
    return EventRead.model_validate(event)


async def receive(session: AsyncSession, check: Check, payload: dict) -> EventRead:
    async with transaction(session) as repos:
        event = await repos.cash.register(check, payload)
        if Check.model_validate(event.payload) != check:
            raise AppError("cash_conflict", "Под этим ID сохранен другой чек.", "id")
        event_id = event.id
    async with transaction(session) as repos:
        await repos.stock.settings(lock=True)
        return await process(repos, event_id)


async def retry(
    session: AsyncSession, actor: int, event_id: int, choices=None
) -> EventRead:
    async with authorized(
        session, actor, Permission.RETRY_CHECK, lock_point=True
    ) as repos:
        return await process(repos, event_id, actor, choices)


async def detail(session: AsyncSession, actor: int, event_id: int) -> EventDetail:
    from app.cash.returns import return_options

    async with authorized(session, actor, Permission.VIEW_WAREHOUSE) as repos:
        event = await get_event(repos, event_id)
        result = EventDetail.model_validate(event)
        result.return_options = await return_options(repos, event)
        return result


async def journal(
    session: AsyncSession, actor: int, offset: int, limit: int
) -> list[EventRead]:
    async with authorized(session, actor, Permission.VIEW_WAREHOUSE) as repos:
        return [
            EventRead.model_validate(event)
            for event in await repos.cash.list_events(offset, limit)
        ]
