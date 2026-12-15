from fastapi import APIRouter, Response

from app.core.schemas import CalendarDay
from app.db.session import SessionDep
from app.reports import service
from app.users.security import ActorId

router = APIRouter(prefix="/reports", tags=["Отчеты"])


@router.get("/replenishment")
async def replenishment(session: SessionDep, actor: ActorId) -> list[dict]:
    return await service.replenishment(session, actor)


@router.get("/replenishment.csv")
async def replenishment_csv(session: SessionDep, actor: ActorId) -> Response:
    return await service.replenishment(session, actor, csv=True)


@router.get("/accounting.csv")
async def accounting_csv(
    date_from: CalendarDay,
    date_to: CalendarDay,
    session: SessionDep,
    actor: ActorId,
) -> Response:
    return await service.accounting(session, actor, date_from, date_to)
