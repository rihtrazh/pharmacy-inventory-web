from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.catalog.models import ProductSeries
from app.db.base import Base, enum_type


class WarehouseSettings(Base):
    __tablename__ = "warehouse_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="single_point"),
        CheckConstraint("expiry_warning_days >= 0", name="expiry_warning_days"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    mdlp_recipient_id: Mapped[str | None] = mapped_column(String(100))
    expiry_warning_days: Mapped[int]


class ReceiptLot(Base):
    __tablename__ = "receipt_lots"
    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    receipt_line_id: Mapped[int] = mapped_column(ForeignKey("document_lines.id"))
    series_id: Mapped[int | None] = mapped_column(ForeignKey("product_series.id"))
    series: Mapped[ProductSeries | None] = relationship(lazy="joined")
    accepted: Mapped[int]
    __table_args__ = (
        CheckConstraint("accepted > 0", name="positive_quantity"),
        UniqueConstraint(
            "receipt_line_id", "series_id", postgresql_nulls_not_distinct=True
        ),
    )


class Zone(StrEnum):
    MAIN = "main"
    QUARANTINE = "quarantine"


class MarkedPack(Base):
    __tablename__ = "marked_packs"
    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    sgtin: Mapped[str] = mapped_column(String(27), unique=True)
    first_lot_id: Mapped[int] = mapped_column(ForeignKey("receipt_lots.id"))


class StockMovement(Base):
    __tablename__ = "stock_movements"
    __table_args__ = (
        CheckConstraint("pack_id IS NULL OR delta IN (-1, 1)", name="pack_unit_delta"),
        CheckConstraint("delta <> 0", name="nonzero_delta"),
        Index("ix_stock_movements_lot_id_zone", "lot_id", "zone"),
    )
    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    line_id: Mapped[int] = mapped_column(ForeignKey("document_lines.id"), index=True)
    lot_id: Mapped[int] = mapped_column(ForeignKey("receipt_lots.id"))
    zone: Mapped[Zone] = mapped_column(enum_type(Zone))
    pack_id: Mapped[int | None] = mapped_column(
        ForeignKey("marked_packs.id"), index=True
    )
    base_movement_id: Mapped[int | None] = mapped_column(
        ForeignKey("stock_movements.id"), index=True
    )
    delta: Mapped[int]


class ExpiryCheck(Base):
    __tablename__ = "expiry_checks"
    __table_args__ = (
        CheckConstraint("length(trim(result)) > 0", name="nonempty_result"),
        Index("ix_expiry_checks_lot_id_zone", "lot_id", "zone"),
        Index("ix_expiry_checks_checked_at_id", "checked_at", "id"),
    )
    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    lot_id: Mapped[int] = mapped_column(ForeignKey("receipt_lots.id"))
    zone: Mapped[Zone] = mapped_column(enum_type(Zone))
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    checked_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    result: Mapped[str] = mapped_column(String(100))
    action_document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"))
