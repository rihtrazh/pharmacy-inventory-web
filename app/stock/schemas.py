from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.core.schemas import Command, ShortText
from app.stock.models import Zone


class PointSettings(Command):
    model_config = ConfigDict(from_attributes=True)
    mdlp_recipient_id: ShortText | None
    expiry_warning_days: Annotated[int, Field(ge=0, le=2147483647, strict=True)]


class Balance(BaseModel):
    product_id: int
    name: str
    on_hand: int
    available: int | None
    scope_zone: Zone | None = None
    as_of: datetime | None = None
