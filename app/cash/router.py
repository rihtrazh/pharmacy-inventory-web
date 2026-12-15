from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.security import APIKeyHeader

from app.cash import service
from app.cash.schemas import Check, EventDetail, EventRead, Retry
from app.core.config import settings
from app.core.integrations import verify_key
from app.core.schemas import DbId, Offset, PageSize
from app.db.session import SessionDep
from app.users.security import ActorId

router = APIRouter(tags=["Кассовые события"])


def require_evotor_key(
    key: Annotated[
        str | None, Depends(APIKeyHeader(name="X-Evotor-Key", auto_error=False))
    ],
):
    verify_key(key, settings.evotor_api_key, "evotor_auth_required")


@router.post("/integrations/evotor/checks", dependencies=[Depends(require_evotor_key)])
async def receive(check: Check, request: Request, session: SessionDep) -> EventRead:
    return await service.receive(session, check, await request.json())


@router.get("/cash-events")
async def journal(
    session: SessionDep, actor: ActorId, offset: Offset = 0, limit: PageSize = 50
) -> list[EventRead]:
    return await service.journal(session, actor, offset, limit)


@router.get("/cash-events/{event_id}")
async def detail(event_id: DbId, session: SessionDep, actor: ActorId) -> EventDetail:
    return await service.detail(session, actor, event_id)


@router.post("/cash-events/{event_id}/retry")
async def retry(
    event_id: DbId, session: SessionDep, actor: ActorId, data: Retry | None = None
) -> EventRead:
    return await service.retry(session, actor, event_id, data.choices if data else [])
