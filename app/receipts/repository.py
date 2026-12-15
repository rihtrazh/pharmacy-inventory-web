from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.documents.models import Document
from app.receipts.models import InvoiceFile


class InvoiceRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def by_hash(self, digest: str):
        query = (
            select(Document, InvoiceFile.version)
            .join(InvoiceFile, InvoiceFile.receipt_id == Document.id)
            .where(InvoiceFile.sha256 == digest)
        )
        return (await self.session.execute(query)).one_or_none()

    async def save(
        self, receipt_id: int, content: bytes, digest: str, actor: int
    ) -> int:
        last = await self.session.scalar(
            select(func.max(InvoiceFile.version)).where(
                InvoiceFile.receipt_id == receipt_id
            )
        )
        version = (last or 0) + 1
        self.session.add(
            InvoiceFile(
                receipt_id=receipt_id,
                version=version,
                content=content,
                sha256=digest,
                uploaded_by=actor,
            )
        )
        await self.session.flush()
        return version
