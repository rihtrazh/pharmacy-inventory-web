from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Identity, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, enum_type


class CheckType(StrEnum):
    SELL = "SELL"
    PAYBACK = "PAYBACK"


class CashStatus(StrEnum):
    RECEIVED = "received"
    REVIEW = "review"
    POSTED = "posted"


class CashEvent(Base):
    __tablename__ = "cash_events"
    __table_args__ = (
        CheckConstraint(
            "(type = 'PAYBACK') = (sale_id IS NOT NULL)", name="sale_reference"
        ),
        CheckConstraint(
            "(status = 'posted') = (document_id IS NOT NULL)", name="posted_document"
        ),
        CheckConstraint(
            "(status = 'review') = (reason IS NOT NULL)", name="review_reason"
        ),
        CheckConstraint(
            "problem_line IS NULL OR (problem_line > 0 AND status = 'review')",
            name="problem_line",
        ),
        CheckConstraint(
            "(retried_by IS NULL) = (retried_at IS NULL)", name="retry_actor"
        ),
    )
    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    external_id: Mapped[str] = mapped_column(unique=True)
    type: Mapped[CheckType] = mapped_column(enum_type(CheckType))
    sale_id: Mapped[str | None]
    payload: Mapped[dict] = mapped_column(JSONB)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    status: Mapped[CashStatus] = mapped_column(
        enum_type(CashStatus), default=CashStatus.RECEIVED
    )
    reason: Mapped[str | None]
    problem_line: Mapped[int | None]
    document_id: Mapped[int | None] = mapped_column(
        ForeignKey("documents.id"), unique=True
    )
    retried_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    retried_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
