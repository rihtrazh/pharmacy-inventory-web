from typing import Annotated

from pydantic import Field, field_validator

from app.core.schemas import Command, DbId, ShortText
from app.stock.models import Zone


class CorrectionLine(Command):
    base_line_id: DbId
    lot_id: DbId
    zone: Zone
    delta: Annotated[int, Field(strict=True, ge=-2147483647, le=2147483647)]
    base_movement_id: DbId | None = None
    sgtin: str | None = None

    @field_validator("delta")
    @classmethod
    def nonzero(cls, value):
        if value == 0:
            raise ValueError("Разница должна быть ненулевой.")
        return value


class Correction(Command):
    base_document_id: DbId
    reason: ShortText
    lines: Annotated[list[CorrectionLine], Field(min_length=1)]
