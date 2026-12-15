from fastapi import APIRouter
from pydantic import AwareDatetime

from app.core.errors import AppError
from app.core.schemas import CalendarDay, DbId, Offset, PageSize
from app.db.session import SessionDep
from app.documents.schemas import DocumentDetail, Revision
from app.stock import corrections, expiry, inventory, operations, service
from app.stock.correction_schemas import Correction
from app.stock.expiry_schemas import (
    CheckAction,
    CheckCreate,
    CheckRead,
    ExpiringLot,
    ExpiryFilter,
    WarningDays,
)
from app.stock.inventory_schemas import (
    InventoryCount,
    InventoryCreate,
    InventoryLineCreate,
)
from app.stock.models import Zone
from app.stock.operation_schemas import (
    Disposal,
    OperationUpdate,
    SupplierReturn,
    Transfer,
)
from app.stock.schemas import Balance, PointSettings
from app.users.security import ActorId

router = APIRouter(tags=["Настройки пункта"])


@router.get("/settings")
async def get_settings(session: SessionDep, actor: ActorId) -> PointSettings:
    return await service.get_settings(session, actor)


@router.put("/settings")
async def update_settings(
    data: PointSettings, session: SessionDep, actor: ActorId
) -> PointSettings:
    return await service.update_settings(session, actor, data)


@router.get("/stock/balances")
async def balances(
    session: SessionDep,
    actor: ActorId,
    offset: Offset = 0,
    limit: PageSize = 50,
    product_id: DbId | None = None,
    zone: Zone | None = None,
    q: str | None = None,
    in_stock: bool | None = None,
    expiry_from: CalendarDay | None = None,
    expiry_to: CalendarDay | None = None,
    at: AwareDatetime | None = None,
) -> list[Balance]:
    if expiry_from and expiry_to and expiry_from > expiry_to:
        raise AppError("invalid_period", "Конец срока раньше начала.")
    if at is not None and (expiry_from is not None or expiry_to is not None):
        raise AppError(
            "invalid_period", "Исторический остаток запрашивается по времени и зоне."
        )
    return await service.balances(
        session,
        actor,
        offset,
        limit,
        product_id,
        zone=zone,
        q=q,
        in_stock=in_stock,
        expiry_from=expiry_from,
        expiry_to=expiry_to,
        at=at,
    )


@router.post("/stock/transfers")
async def transfer(
    data: Transfer, session: SessionDep, actor: ActorId
) -> DocumentDetail:
    return await operations.create(session, actor, "transfer", data)


@router.post("/stock/write-offs")
async def write_off(
    data: Disposal, session: SessionDep, actor: ActorId
) -> DocumentDetail:
    return await operations.create(session, actor, "write_off", data)


@router.post("/stock/supplier-returns")
async def supplier_return(
    data: SupplierReturn, session: SessionDep, actor: ActorId
) -> DocumentDetail:
    return await operations.create(session, actor, "supplier_return", data)


@router.put("/stock/documents/{doc_id}")
async def update_operation(
    doc_id: DbId, data: OperationUpdate, session: SessionDep, actor: ActorId
) -> DocumentDetail:
    return await operations.update(session, actor, doc_id, data)


@router.post("/stock/documents/{doc_id}/post")
async def post_operation(
    doc_id: DbId, data: Revision, session: SessionDep, actor: ActorId
) -> DocumentDetail:
    return await operations.post(session, actor, doc_id, data.revision)


@router.get("/stock/movements")
async def history(
    session: SessionDep,
    actor: ActorId,
    lot_id: DbId | None = None,
    sgtin: str | None = None,
    offset: Offset = 0,
    limit: PageSize = 50,
) -> list[dict]:
    return await service.history(session, actor, lot_id, sgtin, offset, limit)


@router.get("/stock/expiring")
async def expiring(
    session: SessionDep,
    actor: ActorId,
    mode: ExpiryFilter = "warning",
    horizon_days: WarningDays | None = None,
    offset: Offset = 0,
    limit: PageSize = 50,
) -> list[ExpiringLot]:
    return await expiry.expiring(session, actor, mode, horizon_days, offset, limit)


@router.post("/expiry-checks", status_code=201)
async def create_expiry_check(
    data: CheckCreate, session: SessionDep, actor: ActorId
) -> CheckRead:
    return await expiry.create(session, actor, data)


@router.put("/expiry-checks/{check_id}/action")
async def attach_expiry_action(
    check_id: DbId,
    data: CheckAction,
    session: SessionDep,
    actor: ActorId,
) -> CheckRead:
    return await expiry.attach_action(session, actor, check_id, data)


@router.get("/expiry-checks")
async def expiry_checks(
    session: SessionDep,
    actor: ActorId,
    lot_id: DbId | None = None,
    zone: Zone | None = None,
    offset: Offset = 0,
    limit: PageSize = 50,
) -> list[CheckRead]:
    return await expiry.journal(session, actor, lot_id, zone, offset, limit)


@router.post("/stock/corrections")
async def correction(
    data: Correction, session: SessionDep, actor: ActorId
) -> DocumentDetail:
    return await corrections.create(session, actor, data)


@router.post("/inventories")
async def create_inventory(
    data: InventoryCreate, session: SessionDep, actor: ActorId
) -> DocumentDetail:
    return await inventory.create(session, actor, data)


@router.post("/inventories/{doc_id}/lines")
async def add_inventory_line(
    doc_id: DbId, data: InventoryLineCreate, session: SessionDep, actor: ActorId
) -> DocumentDetail:
    return await inventory.add_line(session, actor, doc_id, data)


@router.put("/inventories/{doc_id}/lines/{line_id}")
async def identify_inventory_line(
    doc_id: DbId,
    line_id: DbId,
    data: InventoryLineCreate,
    session: SessionDep,
    actor: ActorId,
) -> DocumentDetail:
    return await inventory.identify(session, actor, doc_id, line_id, data)


@router.post("/inventories/{doc_id}/lines/{line_id}/start")
async def start_inventory_line(
    doc_id: DbId, line_id: DbId, data: Revision, session: SessionDep, actor: ActorId
) -> DocumentDetail:
    return await inventory.start(session, actor, doc_id, line_id, data)


@router.put("/inventories/{doc_id}/lines/{line_id}/count")
async def count_inventory_line(
    doc_id: DbId,
    line_id: DbId,
    data: InventoryCount,
    session: SessionDep,
    actor: ActorId,
) -> DocumentDetail:
    return await inventory.count(session, actor, doc_id, line_id, data)


@router.post("/inventories/{doc_id}/close")
async def close_inventory(
    doc_id: DbId, data: Revision, session: SessionDep, actor: ActorId
) -> DocumentDetail:
    return await inventory.close(session, actor, doc_id, data.revision)


@router.get("/stock/balances/{product_id}")
async def balance_details(
    product_id: DbId,
    session: SessionDep,
    actor: ActorId,
    offset: Offset = 0,
    limit: PageSize = 50,
) -> dict:
    return await service.details(session, actor, product_id, offset, limit)


@router.get("/stock/lots/{lot_id}/movements")
async def lot_history(
    lot_id: DbId,
    date_from: CalendarDay,
    date_to: CalendarDay,
    session: SessionDep,
    actor: ActorId,
    sgtin: str | None = None,
    offset: Offset = 0,
    limit: PageSize = 50,
) -> dict:
    return await service.period_history(
        session, actor, lot_id, sgtin, date_from, date_to, offset, limit
    )
