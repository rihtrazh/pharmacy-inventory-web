from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MdlpMessage(Base):
    """The immutable shipment or acceptance payload and its exchange outcome."""

    __tablename__ = "mdlp_messages"
    __table_args__ = (
        UniqueConstraint("kind", "external_id"),
        Index(
            "uq_mdlp_notification_receipt",
            "receipt_id",
            unique=True,
            postgresql_where=text("kind = 601"),
        ),
        Index(
            "uq_mdlp_active_attempt",
            "receipt_id",
            unique=True,
            postgresql_where=text("kind = 701 AND status <> 'rejected'"),
        ),
        CheckConstraint(
            "(kind = 601 AND notification_id IS NULL AND status IS NULL) OR "
            "(kind = 701 AND notification_id IS NOT NULL AND receipt_id IS NOT NULL "
            "AND status IS NOT NULL AND status IN ('ready','waiting','confirmed','rejected'))",
            name="message_shape",
        ),
        Index(
            "ix_mdlp_messages_shipment",
            "invoice_number",
            "invoice_date",
            "sender_place",
            "recipient_place",
        ),
    )
    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    kind: Mapped[int] = mapped_column(server_default=text("601"))
    external_id: Mapped[str]
    notification_id: Mapped[int | None] = mapped_column(ForeignKey("mdlp_messages.id"))
    status: Mapped[str | None]
    answer: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    diagnostic: Mapped[str | None]
    receipt_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"))
    sender_place: Mapped[str]
    recipient_place: Mapped[str]
    invoice_number: Mapped[str]
    invoice_date: Mapped[date]
    sgtins: Mapped[list[str]] = mapped_column(JSONB)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
