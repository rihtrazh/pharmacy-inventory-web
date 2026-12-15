from fastapi import APIRouter

from app.catalog import service
from app.catalog.schemas import (
    CodeData,
    CodeRead,
    ProductData,
    ProductRead,
    ProductUpdate,
    SupplierData,
    SupplierRead,
    SupplierUpdate,
)
from app.core.schemas import DbId, Offset, PageSize
from app.db.session import SessionDep
from app.users.security import ActorId

router = APIRouter(tags=["Справочники"])


@router.post("/products", status_code=201)
async def create_product(
    data: ProductData, session: SessionDep, actor: ActorId
) -> ProductRead:
    return await service.create_product(session, actor, data)


@router.post("/suppliers", status_code=201)
async def create_supplier(
    data: SupplierData, session: SessionDep, actor: ActorId
) -> SupplierRead:
    return await service.create_supplier(session, actor, data)


@router.post("/product-codes")
async def map_code(data: CodeData, session: SessionDep, actor: ActorId) -> CodeRead:
    return await service.map_code(session, actor, data)


@router.get("/products")
async def list_products(
    session: SessionDep, actor: ActorId, offset: Offset = 0, limit: PageSize = 50
) -> list[ProductRead]:
    return await service.list_products(session, actor, offset, limit)


@router.get("/suppliers")
async def list_suppliers(
    session: SessionDep, actor: ActorId, offset: Offset = 0, limit: PageSize = 50
) -> list[SupplierRead]:
    return await service.list_suppliers(session, actor, offset, limit)


@router.put("/products/{product_id}")
async def update_product(
    product_id: DbId, data: ProductUpdate, session: SessionDep, actor: ActorId
) -> ProductRead:
    return await service.update_product(session, actor, product_id, data)


@router.put("/suppliers/{supplier_id}")
async def update_supplier(
    supplier_id: DbId, data: SupplierUpdate, session: SessionDep, actor: ActorId
) -> SupplierRead:
    return await service.update_supplier(session, actor, supplier_id, data)
