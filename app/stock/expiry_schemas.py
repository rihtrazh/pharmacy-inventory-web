from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.catalog.models import Tracking
from app.core.schemas import Command, DbId, ShortText
from app.stock.models import Zone

type ExpiryFilter = Literal["expired", "warning", "medicine_six_months"]
type WarningDays = Annotated[int, Field(ge=0, le=2147483647)]


class ExpiringLot(BaseModel):
    as_of: date
    lot_id: int
    receipt_id: int
    invoice_number: str
    invoice_date: date
    product_id: int
    name: str
    packaging: str
    tracking: Tracking
    series_number: str | None
    expiry: date
    zone: Zone
    on_hand: int
    needs_transfer: bool


class CheckCreate(Command):
    lot_id: DbId
    zone: Zone
    result: ShortText
    action_document_id: DbId | None = None


class CheckAction(Command):
    action_document_id: DbId


class CheckRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    lot_id: int
    zone: Zone
    checked_at: datetime
    checked_by: int
    result: str
    action_document_id: int | None
