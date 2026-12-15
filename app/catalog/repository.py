from datetime import date

from sqlalchemy import ARRAY, String, any_, cast, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Product, ProductCode, ProductSeries, Supplier
from app.catalog.schemas import CodeData, ProductData, SupplierData
from app.core.errors import AppError
from app.documents.models import Document, DocumentLine
from app.stock.models import ReceiptLot


class CatalogRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_product(self, data: ProductData) -> Product:
        product = Product(**data.model_dump())
        self.session.add(product)
        await self.session.flush()
        return product

    async def create_supplier(self, data: SupplierData) -> Supplier:
        supplier = Supplier(**data.model_dump())
        self.session.add(supplier)
        await self.session.flush()
        return supplier

    async def create_code(self, data: CodeData) -> ProductCode:
        link = ProductCode(**data.model_dump(exclude={"source"}))
        self.session.add(link)
        await self.session.flush()
        return link

    async def suppliers(self, offset: int, limit: int) -> list[Supplier]:
        return list(
            await self.session.scalars(
                select(Supplier).order_by(Supplier.id).offset(offset).limit(limit)
            )
        )

    async def products(self, offset: int, limit: int) -> list[Product]:
        return list(
            await self.session.scalars(
                select(Product).order_by(Product.id).offset(offset).limit(limit)
            )
        )

    async def supplier(self, supplier_id: int) -> Supplier | None:
        return await self.session.get(Supplier, supplier_id)

    async def products_by_id(self, ids: set[int]) -> dict[int, Product]:
        result = await self.session.scalars(select(Product).where(Product.id.in_(ids)))
        return {product.id: product for product in result}

    async def gtin_exists(self, gtin: str, owner_id: int | None = None) -> bool:
        return (
            await self.session.scalar(
                select(Product.id).where(Product.gtin == gtin, Product.id != owner_id)
            )
            is not None
        )

    async def invoice_suppliers(self, inn: str, place: str | None) -> list[Supplier]:
        query = select(Supplier).where(
            Supplier.inn == inn, Supplier.archived.is_(False)
        )
        if place is not None:
            query = query.where(Supplier.mdlp_sender_id == place)
        return list(await self.session.scalars(query.limit(2)))

    async def codes(
        self, supplier_id: int | None, codes: set[str]
    ) -> dict[str, ProductCode]:
        query = select(ProductCode).where(
            ProductCode.supplier_id == supplier_id,
            ProductCode.code == any_(cast(list(codes), ARRAY(String))),
        )
        return {link.code: link for link in await self.session.scalars(query)}

    async def resolve_series(
        self, product_id: int, number: str | None, expiry: date
    ) -> ProductSeries:
        query = select(ProductSeries).where(
            ProductSeries.product_id == product_id, ProductSeries.number == number
        )
        if number is None:
            query = query.where(ProductSeries.expiry == expiry)
        series = await self.session.scalar(query)
        if series is None:
            series = ProductSeries(product_id=product_id, number=number, expiry=expiry)
            self.session.add(series)
        elif series.expiry != expiry:
            # The point lock serializes changes. The caller has cleared this draft's old lots.
            if await self.session.scalar(
                select(ReceiptLot.id).where(ReceiptLot.series_id == series.id).limit(1)
            ):
                raise AppError(
                    "series_conflict",
                    "У известной серии указан другой срок годности.",
                    "lots",
                )
            series.expiry = expiry
        await self.session.flush()
        return series

    async def has_posted_product(self, product_id: int) -> bool:
        return (
            await self.session.scalar(
                select(DocumentLine.id)
                .join(Document)
                .where(
                    DocumentLine.product_id == product_id, Document.status == "posted"
                )
                .limit(1)
            )
            is not None
        )

    async def update_card(self, card, data):
        for field, value in data.model_dump().items():
            setattr(card, field, value)
        await self.session.flush()
        return card
