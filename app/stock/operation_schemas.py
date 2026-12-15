from typing import Annotated

from pydantic import Field, model_validator

from app.core.schemas import Command, DbId, Quantity, ShortText
from app.documents.schemas import Revision
from app.stock.correction_schemas import Correction
from app.stock.models import Zone


class OperationLine(Command):
    lot_id: DbId
    quantity: Annotated[Quantity, Field(gt=0)]
    sgtins: list[str] = Field(default_factory=list)


class Disposal(Command):
    from_zone: Zone
    reason: ShortText
    lines: Annotated[list[OperationLine], Field(min_length=1)]


class Transfer(Disposal):
    to_zone: Zone

    @model_validator(mode="after")
    def different_zones(self):
        if self.from_zone == self.to_zone:
            raise ValueError("Зоны должны различаться.")
        return self


class SupplierReturn(Disposal):
    receipt_id: DbId


class OperationUpdate(Revision):
    operation: dict


def operation_schema(kind):
    return {
        "correction": Correction,
        "transfer": Transfer,
        "write_off": Disposal,
        "supplier_return": SupplierReturn,
    }[kind]
