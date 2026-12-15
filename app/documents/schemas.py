from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, computed_field

from app.core.schemas import Command, ShortText
from app.documents.models import DocumentKind, DocumentState, ScanResult
from app.marking.schemas import Exchange, NotificationCheck
from app.stock.counts import code_differences


class Revision(Command):
    revision: Annotated[int, Field(gt=0, strict=True)]


class Cancel(Revision):
    reason: ShortText


class SeriesRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    number: str | None
    expiry: date


class LotRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    accepted: int
    series: SeriesRead | None


class ScanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    raw: str
    sgtin: str | None
    result: ScanResult
    reason: str | None
    lot_id: int | None


class InvoiceMarking(BaseModel):
    gtin: str
    sgtins: list[str] | None = None


class LineRead(BaseModel):
    count_started_at: datetime | None
    expected_quantity: int | None
    counted_movements: int | None
    actual_quantity: int | None
    lot_id: int | None
    base_line_id: int | None
    model_config = ConfigDict(from_attributes=True)
    id: int
    number: int
    product_id: int | None
    external_code: str | None
    source_name: str
    manufacturer: str
    declared: int
    presented: int | None
    unit_price: Decimal
    lots: list[LotRead]
    accepted: int | None
    reason: str | None
    invoice_series: list[SeriesRead] | None
    invoice_marking: InvoiceMarking | None
    scans: list[ScanRead]
    missing_sgtins: list[str]

    @computed_field
    @property
    def count_missing_sgtins(self) -> list[str]:
        return (
            code_differences(self.scans)[0] if self.actual_quantity is not None else []
        )

    @computed_field
    @property
    def count_extra_sgtins(self) -> list[str]:
        return (
            code_differences(self.scans)[1] if self.actual_quantity is not None else []
        )


class DocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    kind: DocumentKind
    base_document_id: int | None
    revision: int
    status: DocumentState
    supplier_id: int | None
    invoice_number: str
    invoice_date: date
    created_by: int | None
    created_at: datetime
    posted_by: int | None
    posted_at: datetime | None
    cancelled_by: int | None
    cancelled_at: datetime | None
    cancel_reason: str | None


class DocumentDetail(DocumentRead):
    operation: dict | None = None
    exchange: Exchange | None = None
    notification: NotificationCheck | None = None
    lines: list[LineRead]


class PrintedLine(BaseModel):
    series: SeriesRead | None = None
    name: str
    packaging: str
    accepted: int
    unit_price: Decimal
    amount: Decimal


class ReceiptPrint(BaseModel):
    document_id: int
    invoice_number: str
    invoice_date: date
    posted_at: datetime
    supplier: str
    author: str
    lines: list[PrintedLine]
    total: Decimal


class DiscrepancyLine(BaseModel):
    missing_sgtins: list[str]
    scans: list[ScanRead]
    base_line_id: int
    source_name: str
    external_code: str | None
    declared: int
    presented: int
    accepted: int
    reason: str


class DiscrepancyPrint(BaseModel):
    notification: NotificationCheck | None = None
    document_id: int
    base_document_id: int
    invoice_number: str
    invoice_date: date
    posted_at: datetime
    supplier: str
    author: str
    lines: list[DiscrepancyLine]
