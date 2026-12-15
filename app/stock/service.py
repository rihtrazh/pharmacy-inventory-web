from sqlalchemy.ext.asyncio import AsyncSession

from app.core import dates
from app.core.errors import AppError
from app.stock.schemas import Balance, PointSettings
from app.users.permissions import Permission
from app.users.service import authorized


async def get_settings(session: AsyncSession, actor_id: int) -> PointSettings:
    async with authorized(session, actor_id, Permission.MANAGE_SETTINGS) as repos:
        return PointSettings.model_validate(await repos.stock.settings())


async def update_settings(
    session: AsyncSession, actor_id: int, data: PointSettings
) -> PointSettings:
    async with authorized(
        session, actor_id, Permission.MANAGE_SETTINGS, lock_point=True
    ) as repos:
        point = await repos.stock.update_settings(
            data.mdlp_recipient_id, data.expiry_warning_days
        )
        return PointSettings.model_validate(point)


async def balances(
    session: AsyncSession,
    actor: int,
    offset: int,
    limit: int,
    product_id: int | None,
    **filters,
) -> list[Balance]:
    async with authorized(session, actor, Permission.VIEW_WAREHOUSE) as repos:
        return [
            Balance.model_validate(row)
            for row in await repos.stock.balances(offset, limit, product_id, **filters)
        ]


async def history(session, actor, lot_id, sgtin, offset, limit):
    async with authorized(session, actor, Permission.VIEW_WAREHOUSE) as repos:
        return [
            dict(row) for row in await repos.stock.history(lot_id, sgtin, offset, limit)
        ]


async def details(session, actor, product_id, offset, limit):
    async with authorized(
        session, actor, Permission.VIEW_WAREHOUSE, snapshot=True
    ) as repos:
        product = (await repos.catalog.products_by_id({product_id})).get(product_id)
        if product is None:
            raise AppError("catalog_not_found", "Товар не найден.")
        [totals] = await repos.stock.balances(0, 1, product_id)
        positions = []
        for record in await repos.stock.balance_details(product_id, offset, limit):
            row = dict(record)
            row["unavailable_reasons"] = [
                flag
                for flag in (
                    "expired",
                    "missing_expiry",
                    "unconfirmed",
                    "customer_return",
                    "quarantine",
                )
                if row.pop(flag)
            ]
            positions.append(row)
        return {
            "product_id": product_id,
            "name": product.name,
            "on_hand": int(totals["on_hand"]),
            "available": int(totals["available"]),
            "positions": positions,
        }


async def period_history(
    session, actor, lot_id, sgtin, date_from, date_to, offset, limit
):
    start, end = dates.local_period(date_from, date_to)
    async with authorized(
        session, actor, Permission.VIEW_WAREHOUSE, snapshot=True
    ) as repos:
        if await repos.stock.lot_origin(lot_id) is None:
            raise AppError("document_not_found", "Партия не найдена.")
        return await repos.stock.period_history(
            lot_id, sgtin, start, end, offset, limit
        )
