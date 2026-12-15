from datetime import date
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, enum_type


class Tracking(StrEnum):
    PLAIN = "plain"
    EXPIRY = "expiry"
    SERIES_EXPIRY = "series_expiry"
    MEDICINE = "medicine"


class Supplier(Base):
    __tablename__ = "suppliers"
    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    name: Mapped[str]
    inn: Mapped[str] = mapped_column(String(12), index=True)
    mdlp_sender_id: Mapped[str | None]
    archived: Mapped[bool] = mapped_column(Boolean, default=False)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (CheckConstraint("target_stock >= 0", name="nonnegative_target"),)
    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    name: Mapped[str]
    form: Mapped[str | None]
    dosage: Mapped[str | None]
    packaging: Mapped[str]
    manufacturer: Mapped[str]
    gtin: Mapped[str | None] = mapped_column(String(14), unique=True)
    tracking: Mapped[Tracking] = mapped_column(enum_type(Tracking))
    marked: Mapped[bool]
    target_stock: Mapped[int | None]
    archived: Mapped[bool] = mapped_column(default=False)


class ProductCode(Base):
    __tablename__ = "product_codes"
    __table_args__ = (
        UniqueConstraint("supplier_id", "code"),
        Index(
            "uq_cash_product_code",
            "code",
            unique=True,
            postgresql_where=text("supplier_id IS NULL"),
        ),
    )
    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    code: Mapped[str]

    @property
    def source(self) -> str:
        return "cash" if self.supplier_id is None else "supplier"


class ProductSeries(Base):
    __tablename__ = "product_series"
    __table_args__ = (
        UniqueConstraint("product_id", "number"),
        Index(
            "uq_product_series_expiry_only",
            "product_id",
            "expiry",
            unique=True,
            postgresql_where=text("number IS NULL"),
        ),
        CheckConstraint(
            "number IS NULL OR length(trim(number)) > 0", name="nonempty_number"
        ),
    )
    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    number: Mapped[str | None]
    expiry: Mapped[date]
