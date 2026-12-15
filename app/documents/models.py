from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Numeric,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, enum_type
from app.stock.models import ReceiptLot


class DocumentKind(StrEnum):
    INVENTORY = "inventory"
    CORRECTION = "correction"
    SALE = "sale"
    CUSTOMER_RETURN = "customer_return"
    TRANSFER = "transfer"
    WRITE_OFF = "write_off"
    SUPPLIER_RETURN = "supplier_return"
    RECEIPT = "receipt"
    DISCREPANCY = "discrepancy"


class DocumentState(StrEnum):
    DRAFT = "draft"
    POSTED = "posted"
    CANCELLED = "cancelled"


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("kind", "supplier_id", "invoice_number", "invoice_date"),
    )
    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    kind: Mapped[str] = mapped_column(default=DocumentKind.RECEIPT)
    base_document_id: Mapped[int | None] = mapped_column(
        ForeignKey("documents.id"), index=True
    )
    status: Mapped[DocumentState] = mapped_column(
        enum_type(DocumentState), default=DocumentState.DRAFT
    )
    revision: Mapped[int] = mapped_column(default=1)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"))
    sender_place: Mapped[str | None]
    recipient_place: Mapped[str | None]
    invoice_number: Mapped[str]
    invoice_date: Mapped[date]
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    posted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None]
    operation: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    print_data: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    lines: Mapped[list["DocumentLine"]] = relationship(
        order_by="DocumentLine.number", lazy="raise", cascade="all, delete-orphan"
    )


class DocumentLine(Base):
    __tablename__ = "document_lines"
    __table_args__ = (
        UniqueConstraint("document_id", "number"),
        CheckConstraint(
            "expected_quantity >= 0 AND actual_quantity >= 0 AND counted_movements >= 0",
            name="inventory_counts",
        ),
        CheckConstraint(
            "(count_started_at IS NULL) = (expected_quantity IS NULL) AND (count_started_at IS NULL) = (counted_movements IS NULL)",
            name="inventory_snapshot",
        ),
        CheckConstraint(
            "declared > 0 AND presented >= 0 AND unit_price >= 0", name="receipt_values"
        ),
    )
    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"))
    number: Mapped[int]
    external_code: Mapped[str | None]
    source_name: Mapped[str]
    manufacturer: Mapped[str]
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"))
    lot_id: Mapped[int | None] = mapped_column(
        ForeignKey("receipt_lots.id", use_alter=True)
    )
    base_line_id: Mapped[int | None] = mapped_column(ForeignKey("document_lines.id"))
    count_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expected_quantity: Mapped[int | None]
    counted_movements: Mapped[int | None]
    actual_quantity: Mapped[int | None]
    declared: Mapped[int]
    reason: Mapped[str | None]
    invoice_marking: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    invoice_series: Mapped[list[dict] | None] = mapped_column(JSONB(none_as_null=True))
    presented: Mapped[int | None]
    unit_price: Mapped[Decimal] = mapped_column(Numeric(16, 4))
    lots: Mapped[list[ReceiptLot]] = relationship(
        order_by="ReceiptLot.id",
        lazy="raise",
        cascade="all, delete-orphan",
        foreign_keys=[ReceiptLot.receipt_line_id],
    )

    scans: Mapped[list["LineCode"]] = relationship(
        order_by="LineCode.id", lazy="raise", cascade="all, delete-orphan"
    )

    @property
    def missing_sgtins(self) -> list[str]:
        if self.presented is None or not self.invoice_marking:
            return []
        observed = {scan.sgtin for scan in self.scans}
        return [s for s in self.invoice_marking.get("sgtins", []) if s not in observed]

    @property
    def accepted(self) -> int | None:
        return (
            None if self.presented is None else sum(lot.accepted for lot in self.lots)
        )


class ScanResult(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    REPEAT = "repeat"
    EXPECTED = "expected"
    OBSERVED = "observed"


class LineCode(Base):
    __tablename__ = "line_codes"
    __table_args__ = (
        CheckConstraint(
            "(result = 'accepted') = (lot_id IS NOT NULL)", name="accepted_lot"
        ),
        CheckConstraint(
            "result = 'rejected' OR sgtin IS NOT NULL", name="recognized_scan"
        ),
        CheckConstraint(
            "result <> 'rejected' OR reason IS NOT NULL", name="explained_rejection"
        ),
    )
    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    line_id: Mapped[int] = mapped_column(ForeignKey("document_lines.id"), index=True)
    confirmation_id: Mapped[int | None] = mapped_column(ForeignKey("mdlp_messages.id"))
    raw: Mapped[str]
    sgtin: Mapped[str | None] = mapped_column(index=True)
    result: Mapped[ScanResult] = mapped_column(enum_type(ScanResult))
    reason: Mapped[str | None]
    lot_id: Mapped[int | None] = mapped_column(ForeignKey("receipt_lots.id"))
    lot: Mapped[ReceiptLot | None] = relationship(lazy="raise")
