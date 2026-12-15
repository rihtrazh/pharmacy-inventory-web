from datetime import UTC

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import dates
from app.core.errors import AppError
from app.db.transactions import Repositories
from app.documents.models import DocumentKind, DocumentState
from app.stock.expiry_schemas import (
    CheckAction,
    CheckCreate,
    CheckRead,
    ExpiringLot,
    ExpiryFilter,
)
from app.stock.models import Zone
from app.users.permissions import Permission
from app.users.service import authorized


async def expiring(
    session: AsyncSession,
    actor: int,
    mode: ExpiryFilter,
    horizon_days: int | None,
    offset: int,
    limit: int,
) -> list[ExpiringLot]:
    async with authorized(session, actor, Permission.VIEW_WAREHOUSE) as repos:
        day = dates.warehouse_now().date()
        rows = await repos.stock.expiring(day, mode, horizon_days, offset, limit)
        return [ExpiringLot.model_validate(row) for row in rows]


async def validate_action(
    repos: Repositories, document_id: int, lot_id: int, zone: Zone
) -> None:
    # Caller locks the point and the action document before inspecting the check.
    doc = await repos.documents.get(document_id)
    if doc is None:
        raise AppError("document_not_found", "Документ действия не найден.")
    if doc.status != DocumentState.POSTED or doc.kind not in (
        DocumentKind.TRANSFER,
        DocumentKind.WRITE_OFF,
    ):
        raise AppError(
            "expiry_action_conflict", "Нужно проведенное перемещение или списание."
        )
    if not await repos.stock.action_affects_zone(document_id, lot_id, zone):
        raise AppError(
            "expiry_action_conflict",
            "Документ не выводит товар из проверенной партии и зоны.",
        )


async def create(session: AsyncSession, actor: int, data: CheckCreate) -> CheckRead:
    async with authorized(
        session,
        actor,
        Permission.OPERATE_STOCK,
        lock_point=True,
        lock_document_id=data.action_document_id,
    ) as repos:
        checked_at = dates.warehouse_now()
        origin = await repos.stock.lot_origin(data.lot_id)
        if origin is None or origin[2].status != DocumentState.POSTED:
            raise AppError(
                "stock_operation", "Проведенная приходная партия не найдена."
            )
        if origin[0].series is None:
            raise AppError("stock_operation", "У партии отсутствует срок годности.")
        if data.action_document_id is not None:
            await validate_action(
                repos, data.action_document_id, data.lot_id, data.zone
            )
        elif not await repos.stock.quantity_in_zone(
            data.lot_id, data.zone, checked_at.date()
        ):
            raise AppError(
                "stock_operation",
                "В этой зоне нет остатка партии. Для выполненного действия укажите его документ.",
            )
        check = await repos.stock.create_expiry_check(
            data, actor, checked_at.astimezone(UTC)
        )
        return CheckRead.model_validate(check)


async def attach_action(
    session: AsyncSession,
    actor: int,
    check_id: int,
    data: CheckAction,
) -> CheckRead:
    async with authorized(
        session,
        actor,
        Permission.OPERATE_STOCK,
        lock_point=True,
        lock_document_id=data.action_document_id,
    ) as repos:
        check = await repos.stock.expiry_check(check_id, lock=True)
        if check is None:
            raise AppError("expiry_check_not_found", "Запись проверки не найдена.")
        if check.action_document_id == data.action_document_id:
            return CheckRead.model_validate(check)
        if check.action_document_id is not None:
            raise AppError(
                "expiry_action_conflict", "К проверке уже присоединен другой документ."
            )
        await validate_action(repos, data.action_document_id, check.lot_id, check.zone)
        await repos.stock.link_expiry_action(check, data.action_document_id)
        return CheckRead.model_validate(check)


async def journal(
    session: AsyncSession,
    actor: int,
    lot_id: int | None,
    zone: Zone | None,
    offset: int,
    limit: int,
) -> list[CheckRead]:
    async with authorized(session, actor, Permission.VIEW_WAREHOUSE) as repos:
        return [
            CheckRead.model_validate(check)
            for check in await repos.stock.expiry_checks(lot_id, zone, offset, limit)
        ]
