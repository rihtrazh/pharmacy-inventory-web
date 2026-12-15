from sqlalchemy.ext.asyncio import AsyncSession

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
from app.core.errors import AppError
from app.users.permissions import Permission
from app.users.service import authorized


async def create_product(
    session: AsyncSession, actor: int, data: ProductData
) -> ProductRead:
    async with authorized(
        session, actor, Permission.MANAGE_CATALOG, lock_point=True
    ) as repos:
        if data.gtin and await repos.catalog.gtin_exists(data.gtin):
            raise AppError(
                "duplicate_gtin", "Фасовка с таким GTIN уже существует.", "gtin"
            )
        return ProductRead.model_validate(await repos.catalog.create_product(data))


async def create_supplier(
    session: AsyncSession, actor: int, data: SupplierData
) -> SupplierRead:
    async with authorized(
        session, actor, Permission.MANAGE_CATALOG, lock_point=True
    ) as repos:
        return SupplierRead.model_validate(await repos.catalog.create_supplier(data))


async def map_code(session: AsyncSession, actor: int, data: CodeData) -> CodeRead:
    async with authorized(
        session, actor, Permission.MAP_PRODUCT_CODE, lock_point=True
    ) as repos:
        links = await repos.catalog.codes(data.supplier_id, {data.code})
        if link := links.get(data.code):
            if link.product_id != data.product_id:
                raise AppError(
                    "code_conflict",
                    "Внешний код уже связан с другой фасовкой.",
                    "code",
                )
            return CodeRead.model_validate(link)
        if data.supplier_id is not None:
            supplier = await repos.catalog.supplier(data.supplier_id)
            if not supplier or supplier.archived:
                raise AppError(
                    "catalog_not_found", "Нужна действующая карточка поставщика."
                )
        product = (await repos.catalog.products_by_id({data.product_id})).get(
            data.product_id
        )
        if not product or product.archived:
            raise AppError("catalog_not_found", "Нужна действующая карточка товара.")
        return CodeRead.model_validate(await repos.catalog.create_code(data))


async def list_products(
    session: AsyncSession, actor: int, offset: int, limit: int
) -> list[ProductRead]:
    async with authorized(session, actor, Permission.VIEW_WAREHOUSE) as repos:
        return [
            ProductRead.model_validate(row)
            for row in await repos.catalog.products(offset, limit)
        ]


async def list_suppliers(
    session: AsyncSession, actor: int, offset: int, limit: int
) -> list[SupplierRead]:
    async with authorized(session, actor, Permission.VIEW_WAREHOUSE) as repos:
        return [
            SupplierRead.model_validate(row)
            for row in await repos.catalog.suppliers(offset, limit)
        ]


async def update_product(session, actor, product_id, data: ProductUpdate):
    async with authorized(
        session, actor, Permission.MANAGE_CATALOG, lock_point=True
    ) as repos:
        product = (await repos.catalog.products_by_id({product_id})).get(product_id)
        if product is None:
            raise AppError("catalog_not_found", "Товар не найден.")
        identity = (
            "form",
            "dosage",
            "packaging",
            "manufacturer",
            "gtin",
            "tracking",
            "marked",
        )
        if any(
            getattr(product, key) != getattr(data, key) for key in identity
        ) and await repos.catalog.has_posted_product(product_id):
            raise AppError(
                "catalog_identity",
                "После проведения нельзя менять идентичность товара. Создайте другую карточку.",
            )
        if data.gtin and await repos.catalog.gtin_exists(data.gtin, product_id):
            raise AppError(
                "duplicate_gtin", "Фасовка с таким GTIN уже существует.", "gtin"
            )
        return ProductRead.model_validate(
            await repos.catalog.update_card(product, data)
        )


async def update_supplier(session, actor, supplier_id, data: SupplierUpdate):
    async with authorized(
        session, actor, Permission.MANAGE_CATALOG, lock_point=True
    ) as repos:
        supplier = await repos.catalog.supplier(supplier_id)
        if supplier is None:
            raise AppError("catalog_not_found", "Поставщик не найден.")
        return SupplierRead.model_validate(
            await repos.catalog.update_card(supplier, data)
        )
