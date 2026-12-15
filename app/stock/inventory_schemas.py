from pydantic import Field, model_validator

from app.core.schemas import Command, DbId, Quantity, ShortText
from app.documents.schemas import Revision
from app.stock.models import Zone


class InventoryCreate(Command):
    zone: Zone


class InventoryLineCreate(Revision):
    lot_id: DbId | None = None
    product_id: DbId | None = None
    reason: ShortText | None = None

    @model_validator(mode="after")
    def identified(self):
        if self.lot_id is None and (self.product_id is None or self.reason is None):
            raise ValueError("Для неустановленной партии нужны товар и пояснение.")
        return self


class InventoryCount(Revision):
    quantity: Quantity | None
    codes: list[str] = Field(default_factory=list)
    reason: ShortText | None = None
