from datetime import UTC, date, datetime

from sqlalchemy import (
    ARRAY,
    Integer,
    String,
    and_,
    any_,
    cast,
    func,
    literal,
    or_,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.catalog.models import Product, ProductCode, ProductSeries, Tracking
from app.core import dates
from app.documents.models import (
    Document,
    DocumentLine,
    DocumentState,
    LineCode,
    ScanResult,
)
from app.marking.models import MdlpMessage
from app.stock.expiry_schemas import CheckCreate, ExpiryFilter
from app.stock.models import (
    ExpiryCheck,
    MarkedPack,
    ReceiptLot,
    StockMovement,
    WarehouseSettings,
    Zone,
)


class StockRepository:
    def __init__(self, session: AsyncSession):
        self.session = session
        self._operation_time: datetime | None = None

    async def settings(self, *, lock: bool = False) -> WarehouseSettings:
        query = select(WarehouseSettings).where(WarehouseSettings.id == 1)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        # Missing singleton is an initialization error.
        point = (await self.session.scalars(query)).one()
        return point

    async def update_settings(
        self, recipient: str | None, days: int
    ) -> WarehouseSettings:
        query = (
            update(WarehouseSettings)
            .where(WarehouseSettings.id == 1)
            .values(mdlp_recipient_id=recipient, expiry_warning_days=days)
            .returning(WarehouseSettings)
        )
        return (await self.session.scalars(query)).one()

    async def packs_by_code(self, codes: list[str]) -> dict[str, MarkedPack]:
        # A single PostgreSQL array parameter also handles large deliveries.
        rows = await self.session.scalars(
            select(MarkedPack).where(
                MarkedPack.sgtin == any_(cast(codes, ARRAY(String)))
            )
        )
        return {pack.sgtin: pack for pack in rows}

    async def occupied_pack_ids(self, ids: list[int]) -> set[int]:
        query = (
            select(StockMovement.pack_id)
            .join(DocumentLine, DocumentLine.id == StockMovement.line_id)
            .join(Document, Document.id == DocumentLine.document_id)
            .where(
                Document.status == DocumentState.POSTED,
                StockMovement.pack_id == any_(cast(ids, ARRAY(Integer))),
            )
            .group_by(StockMovement.pack_id)
            .having(func.sum(StockMovement.delta) != 0)
        )
        return set(await self.session.scalars(query))

    async def add_packs(self, packs: list[MarkedPack]) -> None:
        self.session.add_all(packs)
        await self.session.flush()

    async def record_movements(self, entries: list[StockMovement]) -> None:
        self.session.add_all(entries)
        await self.session.flush()

    def net_positions(self, at=None):
        query = (
            select(
                StockMovement.lot_id,
                StockMovement.zone,
                StockMovement.pack_id,
                func.sum(StockMovement.delta).label("quantity"),
            )
            .join(DocumentLine, DocumentLine.id == StockMovement.line_id)
            .join(Document, Document.id == DocumentLine.document_id)
            .where(Document.status == DocumentState.POSTED)
        )
        if at is not None:
            query = query.where(Document.posted_at <= at)
        return (
            query.group_by(
                StockMovement.lot_id, StockMovement.zone, StockMovement.pack_id
            )
            .having(func.sum(StockMovement.delta) > 0)
            .subquery()
        )

    def positions(self, day: date):
        """One positive balance per lot, zone and individual pack (if marked)."""
        net = self.net_positions()
        confirmed = (
            select(LineCode.id)
            .join(MdlpMessage, MdlpMessage.id == LineCode.confirmation_id)
            .where(
                LineCode.line_id == ReceiptLot.receipt_line_id,
                LineCode.lot_id == net.c.lot_id,
                LineCode.sgtin == MarkedPack.sgtin,
                LineCode.result == ScanResult.ACCEPTED,
                MdlpMessage.kind == 701,
                MdlpMessage.status == "confirmed",
                MdlpMessage.receipt_id == DocumentLine.document_id,
            )
            .exists()
        )
        returned = self.customer_return_exists(net.c.lot_id, net.c.pack_id)
        expired = func.coalesce(ProductSeries.expiry < day, False)
        missing_expiry = and_(
            ReceiptLot.series_id.is_(None), Product.tracking != Tracking.PLAIN
        )
        unconfirmed = and_(Product.marked.is_(True), ~confirmed)
        returned_pack = and_(Product.marked.is_(True), returned)
        eligible = and_(~expired, ~missing_expiry, ~unconfirmed, ~returned_pack)
        return (
            select(
                DocumentLine.product_id,
                net,
                expired.label("expired"),
                missing_expiry.label("missing_expiry"),
                unconfirmed.label("unconfirmed"),
                returned_pack.label("customer_return"),
                (net.c.zone == Zone.QUARANTINE).label("quarantine"),
                eligible.label("fit"),
                and_(net.c.zone == Zone.MAIN, eligible).label("eligible"),
                ProductSeries.expiry,
                MarkedPack.sgtin,
            )
            .select_from(net)
            .join(ReceiptLot, ReceiptLot.id == net.c.lot_id)
            .join(DocumentLine, DocumentLine.id == ReceiptLot.receipt_line_id)
            .join(Product, Product.id == DocumentLine.product_id)
            .outerjoin(ProductSeries, ProductSeries.id == ReceiptLot.series_id)
            .outerjoin(MarkedPack, MarkedPack.id == net.c.pack_id)
            .subquery()
        )

    def balance_query(self, *, zone=None, expiry_from=None, expiry_to=None, at=None):
        day = self.operation_time().astimezone(dates.WAREHOUSE_ZONE).date()
        positions = self.net_positions(at) if at else self.positions(day)
        available = (
            literal(0)
            if at
            else func.coalesce(
                func.sum(positions.c.quantity).filter(positions.c.eligible), 0
            )
        )
        query = select(
            positions.c.product_id if at is None else DocumentLine.product_id,
            func.sum(positions.c.quantity).label("on_hand"),
            available.label("available"),
        )
        if at:
            query = (
                query.select_from(positions)
                .join(ReceiptLot, ReceiptLot.id == positions.c.lot_id)
                .join(DocumentLine, DocumentLine.id == ReceiptLot.receipt_line_id)
            )
        if zone is not None:
            query = query.where(positions.c.zone == zone)
        if expiry_from is not None:
            query = query.where(positions.c.expiry >= expiry_from)
        if expiry_to is not None:
            query = query.where(positions.c.expiry <= expiry_to)
        amounts = query.group_by(
            DocumentLine.product_id if at else positions.c.product_id
        ).subquery()
        return select(
            Product.id.label("product_id"),
            Product.name,
            Product.packaging,
            Product.target_stock,
            Product.archived,
            func.coalesce(amounts.c.on_hand, 0).label("on_hand"),
            func.coalesce(amounts.c.available, 0).label("available"),
        ).outerjoin(amounts, amounts.c.product_id == Product.id)

    async def balances(
        self,
        offset,
        limit,
        product_id,
        *,
        zone=None,
        q=None,
        in_stock=None,
        expiry_from=None,
        expiry_to=None,
        at=None,
    ):
        query = self.balance_query(
            zone=zone, expiry_from=expiry_from, expiry_to=expiry_to, at=at
        )
        if product_id is not None:
            query = query.where(Product.id == product_id)
        if q:
            code = (
                select(ProductCode.id)
                .where(
                    ProductCode.product_id == Product.id,
                    ProductCode.code.contains(q, autoescape=True),
                )
                .exists()
            )
            pack_code = (
                select(MarkedPack.id)
                .join(ReceiptLot, ReceiptLot.id == MarkedPack.first_lot_id)
                .join(DocumentLine, DocumentLine.id == ReceiptLot.receipt_line_id)
                .where(
                    DocumentLine.product_id == Product.id,
                    MarkedPack.sgtin.contains(q, autoescape=True),
                )
                .exists()
            )
            query = query.where(
                or_(
                    pack_code,
                    Product.name.icontains(q, autoescape=True),
                    Product.gtin.contains(q, autoescape=True),
                    cast(Product.id, String) == q,
                    code,
                )
            )
        rows = query.subquery()
        query = select(rows)
        if in_stock is not None:
            query = query.where(
                (rows.c.on_hand > 0) if in_stock else (rows.c.on_hand == 0)
            )
        result = (
            await self.session.execute(
                query.order_by(rows.c.product_id).offset(offset).limit(limit)
            )
        ).mappings()
        return [
            dict(row)
            | {
                "scope_zone": zone,
                "as_of": at,
                "available": None if at else row["available"],
            }
            for row in result
        ]

    async def replenishment(self):
        balances = self.balance_query().subquery()
        required = func.greatest(0, balances.c.target_stock - balances.c.available)
        query = (
            select(
                balances.c.product_id,
                balances.c.name,
                balances.c.packaging,
                balances.c.target_stock,
                balances.c.available,
                required.label("required"),
            )
            .where(
                balances.c.archived.is_(False),
                balances.c.target_stock.is_not(None),
                required > 0,
            )
            .order_by(balances.c.name, balances.c.product_id)
        )
        return (await self.session.execute(query)).mappings().all()

    async def balance_details(self, product_id, offset, limit):
        positions = self.positions(
            self.operation_time().astimezone(dates.WAREHOUSE_ZONE).date()
        )
        query = (
            select(
                positions,
                Document.id.label("receipt_id"),
                Document.invoice_number,
                Document.invoice_date,
                ProductSeries.number.label("series_number"),
            )
            .join(ReceiptLot, ReceiptLot.id == positions.c.lot_id)
            .join(DocumentLine, DocumentLine.id == ReceiptLot.receipt_line_id)
            .join(Document, Document.id == DocumentLine.document_id)
            .outerjoin(ProductSeries, ProductSeries.id == ReceiptLot.series_id)
            .where(positions.c.product_id == product_id)
            .order_by(positions.c.lot_id, positions.c.zone, positions.c.pack_id)
            .offset(offset)
            .limit(limit)
        )
        return (await self.session.execute(query)).mappings().all()

    async def stock_positions(self):
        positions = self.positions(
            self.operation_time().astimezone(dates.WAREHOUSE_ZONE).date()
        )
        query = (
            select(positions, Document.posted_at)
            .join(ReceiptLot, ReceiptLot.id == positions.c.lot_id)
            .join(DocumentLine, DocumentLine.id == ReceiptLot.receipt_line_id)
            .join(Document, Document.id == DocumentLine.document_id)
            .order_by(
                positions.c.expiry.asc().nulls_last(),
                Document.posted_at,
                positions.c.lot_id,
                positions.c.pack_id,
            )
        )
        return [dict(row) for row in (await self.session.execute(query)).mappings()]

    async def lot_origin(self, lot_id: int):
        query = (
            select(ReceiptLot, DocumentLine, Document)
            .join(DocumentLine, DocumentLine.id == ReceiptLot.receipt_line_id)
            .join(Document, Document.id == DocumentLine.document_id)
            .where(ReceiptLot.id == lot_id)
        )
        return (await self.session.execute(query)).one_or_none()

    async def sale_movements(self, document_id: int):
        query = (
            select(StockMovement, DocumentLine.product_id, MarkedPack.sgtin)
            .join(DocumentLine, DocumentLine.id == StockMovement.line_id)
            .outerjoin(MarkedPack, MarkedPack.id == StockMovement.pack_id)
            .where(DocumentLine.document_id == document_id, StockMovement.delta < 0)
            .order_by(StockMovement.id)
        )
        return (await self.session.execute(query)).all()

    async def returned_quantities(self, ids: list[int]):
        query = (
            select(StockMovement.base_movement_id, func.sum(StockMovement.delta))
            .join(DocumentLine, DocumentLine.id == StockMovement.line_id)
            .join(Document, Document.id == DocumentLine.document_id)
            .where(StockMovement.base_movement_id.in_(ids), Document.status == "posted")
            .group_by(StockMovement.base_movement_id)
        )
        return dict((await self.session.execute(query)).all())

    async def return_lot_details(self, ids: set[int]):
        query = (
            select(
                ReceiptLot.id,
                DocumentLine.document_id.label("receipt_id"),
                ProductSeries.number.label("series"),
                ProductSeries.expiry,
            )
            .join(DocumentLine, DocumentLine.id == ReceiptLot.receipt_line_id)
            .outerjoin(ProductSeries, ProductSeries.id == ReceiptLot.series_id)
            .where(ReceiptLot.id.in_(ids))
        )
        return {row.id: row for row in (await self.session.execute(query)).all()}

    def customer_return_exists(self, lot_id, pack_id):
        return_line, return_doc = aliased(DocumentLine), aliased(Document)
        return (
            select(StockMovement.id)
            .join(return_line, return_line.id == StockMovement.line_id)
            .join(return_doc, return_doc.id == return_line.document_id)
            .where(
                StockMovement.lot_id == lot_id,
                StockMovement.pack_id == pack_id,
                return_doc.kind == "customer_return",
                return_doc.status == "posted",
            )
            .exists()
        )

    async def has_customer_return(self, lot_id: int, pack_id: int | None):
        return await self.session.scalar(
            select(self.customer_return_exists(lot_id, pack_id))
        )

    def history_query(self, lot_id, sgtin):
        query = (
            select(
                StockMovement.id,
                Document.id.label("document_id"),
                Document.kind,
                Document.posted_at,
                DocumentLine.reason,
                StockMovement.line_id,
                StockMovement.lot_id,
                StockMovement.zone,
                StockMovement.delta,
                MarkedPack.sgtin,
                StockMovement.base_movement_id,
            )
            .join(DocumentLine, DocumentLine.id == StockMovement.line_id)
            .join(Document, Document.id == DocumentLine.document_id)
            .outerjoin(MarkedPack, MarkedPack.id == StockMovement.pack_id)
            .where(Document.status == "posted")
        )
        if lot_id is not None:
            query = query.where(StockMovement.lot_id == lot_id)
        if sgtin is not None:
            query = query.where(MarkedPack.sgtin == sgtin)
        return query

    async def history(self, lot_id, sgtin, offset, limit):
        query = self.history_query(lot_id, sgtin)
        return (
            (
                await self.session.execute(
                    query.order_by(StockMovement.id).offset(offset).limit(limit)
                )
            )
            .mappings()
            .all()
        )

    async def latest_pack_movement(self, pack_id):
        query = (
            select(StockMovement.id)
            .join(DocumentLine, DocumentLine.id == StockMovement.line_id)
            .join(Document, Document.id == DocumentLine.document_id)
            .where(StockMovement.pack_id == pack_id, Document.status == "posted")
            .order_by(StockMovement.id.desc())
            .limit(1)
        )
        return await self.session.scalar(query)

    async def expiring(
        self,
        day: date,
        mode: ExpiryFilter,
        horizon_days: int | None,
        offset: int,
        limit: int,
    ):
        positions = self.positions(day)
        quantities = (
            select(
                positions.c.lot_id,
                positions.c.zone,
                func.sum(positions.c.quantity).label("on_hand"),
            )
            .group_by(positions.c.lot_id, positions.c.zone)
            .subquery()
        )
        query = (
            select(
                literal(day).label("as_of"),
                ReceiptLot.id.label("lot_id"),
                Document.id.label("receipt_id"),
                Document.invoice_number,
                Document.invoice_date,
                Product.id.label("product_id"),
                Product.name,
                Product.packaging,
                Product.tracking,
                ProductSeries.number.label("series_number"),
                ProductSeries.expiry,
                quantities.c.zone,
                quantities.c.on_hand,
                and_(ProductSeries.expiry < day, quantities.c.zone == Zone.MAIN).label(
                    "needs_transfer"
                ),
            )
            .select_from(quantities)
            .join(ReceiptLot, ReceiptLot.id == quantities.c.lot_id)
            .join(ProductSeries, ProductSeries.id == ReceiptLot.series_id)
            .join(DocumentLine, DocumentLine.id == ReceiptLot.receipt_line_id)
            .join(Document, Document.id == DocumentLine.document_id)
            .join(Product, Product.id == DocumentLine.product_id)
        )
        if mode == "expired":
            query = query.where(ProductSeries.expiry < day)
        elif mode == "medicine_six_months":
            query = query.where(
                Product.tracking == Tracking.MEDICINE,
                ProductSeries.expiry >= day,
                ProductSeries.expiry < dates.six_months_after(day),
            )
        else:
            query = query.join(WarehouseSettings, WarehouseSettings.id == 1)
            horizon = (
                WarehouseSettings.expiry_warning_days
                if horizon_days is None
                else horizon_days
            )
            # Comparing the day difference also supports large configured horizons.
            query = query.where(
                ProductSeries.expiry >= day, ProductSeries.expiry - day <= horizon
            )
        return (
            (
                await self.session.execute(
                    query.order_by(
                        ProductSeries.expiry, ReceiptLot.id, quantities.c.zone
                    )
                    .offset(offset)
                    .limit(limit)
                )
            )
            .mappings()
            .all()
        )

    async def quantity_in_zone(self, lot_id: int, zone: Zone, day: date) -> int:
        positions = self.positions(day)
        return await self.session.scalar(
            select(func.coalesce(func.sum(positions.c.quantity), 0)).where(
                positions.c.lot_id == lot_id, positions.c.zone == zone
            )
        )

    async def action_affects_zone(
        self, document_id: int, lot_id: int, zone: Zone
    ) -> bool:
        query = (
            select(StockMovement.id)
            .join(DocumentLine, DocumentLine.id == StockMovement.line_id)
            .where(
                DocumentLine.document_id == document_id,
                StockMovement.lot_id == lot_id,
                StockMovement.zone == zone,
                StockMovement.delta < 0,
            )
            .limit(1)
        )
        return await self.session.scalar(query) is not None

    async def create_expiry_check(
        self, data: CheckCreate, actor: int, checked_at: datetime
    ) -> ExpiryCheck:
        check = ExpiryCheck(
            **data.model_dump(), checked_by=actor, checked_at=checked_at
        )
        self.session.add(check)
        await self.session.flush()
        return check

    async def expiry_check(
        self, check_id: int, *, lock: bool = False
    ) -> ExpiryCheck | None:
        query = select(ExpiryCheck).where(ExpiryCheck.id == check_id)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return await self.session.scalar(query)

    async def link_expiry_action(self, check: ExpiryCheck, document_id: int) -> None:
        check.action_document_id = document_id
        await self.session.flush()

    async def expiry_checks(
        self, lot_id: int | None, zone: Zone | None, offset: int, limit: int
    ):
        query = select(ExpiryCheck)
        if lot_id is not None:
            query = query.where(ExpiryCheck.lot_id == lot_id)
        if zone is not None:
            query = query.where(ExpiryCheck.zone == zone)
        return list(
            await self.session.scalars(
                query.order_by(ExpiryCheck.checked_at.desc(), ExpiryCheck.id.desc())
                .offset(offset)
                .limit(limit)
            )
        )

    async def movement(self, movement_id):
        query = (
            select(StockMovement, DocumentLine, Document)
            .join(DocumentLine, DocumentLine.id == StockMovement.line_id)
            .join(Document, Document.id == DocumentLine.document_id)
            .where(StockMovement.id == movement_id)
        )
        return (await self.session.execute(query)).one_or_none()

    async def correction_deltas(self, base_document_id):
        keys = (
            DocumentLine.base_line_id,
            StockMovement.lot_id,
            StockMovement.zone,
            StockMovement.pack_id,
        )
        query = (
            select(*keys, func.sum(StockMovement.delta))
            .join(DocumentLine, DocumentLine.id == StockMovement.line_id)
            .join(Document, Document.id == DocumentLine.document_id)
            .where(
                Document.base_document_id == base_document_id,
                Document.kind == "correction",
                Document.status == "posted",
            )
            .group_by(*keys)
        )
        return {
            tuple(row[:4]): row[4] for row in (await self.session.execute(query)).all()
        }

    async def document_movements(self, document_id):
        return list(
            await self.session.scalars(
                select(StockMovement)
                .join(DocumentLine, DocumentLine.id == StockMovement.line_id)
                .where(DocumentLine.document_id == document_id)
                .order_by(StockMovement.id)
            )
        )

    def operation_time(self) -> datetime:
        if self._operation_time is None:
            # First warehouse read happens after the point and document locks.
            self._operation_time = dates.warehouse_now().astimezone(UTC)
        return self._operation_time

    async def inventory_snapshot(self, zone):
        query = (
            select(
                StockMovement.lot_id,
                func.sum(StockMovement.delta),
                func.count(StockMovement.id),
            )
            .join(DocumentLine, DocumentLine.id == StockMovement.line_id)
            .join(Document, Document.id == DocumentLine.document_id)
            .where(Document.status == "posted", StockMovement.zone == zone)
            .group_by(StockMovement.lot_id)
        )
        return {
            lot: (quantity, count)
            for lot, quantity, count in (await self.session.execute(query)).all()
        }

    async def pack_in_lot_history(self, pack_id, lot_id):
        return (
            await self.session.scalar(
                select(StockMovement.id)
                .join(DocumentLine, DocumentLine.id == StockMovement.line_id)
                .join(Document, Document.id == DocumentLine.document_id)
                .where(
                    StockMovement.pack_id == pack_id,
                    StockMovement.lot_id == lot_id,
                    Document.status == "posted",
                )
                .limit(1)
            )
            is not None
        )

    async def period_history(self, lot_id, sgtin, start, end, offset, limit):
        query = self.history_query(lot_id, sgtin)
        rows = query.subquery()
        opening = await self.session.scalar(
            select(func.coalesce(func.sum(rows.c.delta), 0)).where(
                rows.c.posted_at < start
            )
        )
        period = query.where(Document.posted_at >= start)
        if end is not None:
            period = period.where(Document.posted_at < end)
        selected = period.subquery()
        change = await self.session.scalar(
            select(func.coalesce(func.sum(selected.c.delta), 0))
        )
        page = (
            (
                await self.session.execute(
                    period.order_by(Document.posted_at, StockMovement.id)
                    .offset(offset)
                    .limit(limit)
                )
            )
            .mappings()
            .all()
        )
        return {
            "opening": opening,
            "change": change,
            "closing": opening + change,
            "movements": [dict(row) for row in page],
        }
