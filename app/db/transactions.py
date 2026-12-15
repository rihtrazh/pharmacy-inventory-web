from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.cash.repository import CashRepository
from app.catalog.repository import CatalogRepository
from app.documents.repository import DocumentRepository
from app.marking.repository import MarkingRepository
from app.receipts.repository import InvoiceRepository
from app.reports.repository import ReportRepository
from app.stock.repository import StockRepository
from app.users.repository import UserRepository


@dataclass
class Repositories:
    reports: ReportRepository
    cash: CashRepository
    marking: MarkingRepository
    users: UserRepository
    stock: StockRepository
    catalog: CatalogRepository
    documents: DocumentRepository
    invoices: InvoiceRepository


@asynccontextmanager
async def transaction(
    session: AsyncSession, *, snapshot=False
) -> AsyncIterator[Repositories]:
    async with session.begin():
        if snapshot:
            await session.execute(
                text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            )
        yield Repositories(
            reports=ReportRepository(session),
            cash=CashRepository(session),
            marking=MarkingRepository(session),
            users=UserRepository(session),
            stock=StockRepository(session),
            catalog=CatalogRepository(session),
            documents=DocumentRepository(session),
            invoices=InvoiceRepository(session),
        )
