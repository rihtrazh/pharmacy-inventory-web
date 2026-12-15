from typing import Annotated, Literal

from pydantic import ConfigDict, Field, model_validator

from app.catalog.models import Tracking
from app.core.schemas import Command, DbId, Quantity, ShortText

type Inn = Annotated[str, Field(pattern=r"^(?:[0-9]{10}|[0-9]{12})$")]
type ExternalCode = Annotated[
    str,
    Field(min_length=1, max_length=500, pattern=r"^[^\s\x00](?:[^\x00]*[^\s\x00])?$"),
]


class SupplierData(Command):
    name: ShortText
    inn: Inn
    mdlp_sender_id: ShortText | None = None


class SupplierRead(SupplierData):
    model_config = ConfigDict(from_attributes=True)
    id: int
    archived: bool


class ProductData(Command):
    name: ShortText
    form: ShortText | None = None
    dosage: ShortText | None = None
    packaging: ShortText
    manufacturer: ShortText
    gtin: Annotated[str, Field(pattern=r"^[0-9]{14}$")] | None = None
    tracking: Tracking
    marked: bool
    target_stock: Quantity | None = None


class ProductRead(ProductData):
    model_config = ConfigDict(from_attributes=True)
    id: int
    archived: bool


class CodeData(Command):
    supplier_id: DbId | None = None
    source: Literal["supplier", "cash"] = "supplier"
    code: ExternalCode
    product_id: DbId

    @model_validator(mode="after")
    def check_source(self):
        if (self.source == "supplier") != (self.supplier_id is not None):
            raise ValueError("ID поставщика требуется только для кода поставщика.")
        return self


class CodeRead(CodeData):
    model_config = ConfigDict(from_attributes=True)
    id: int


class ProductUpdate(ProductData):
    archived: bool = False


class SupplierUpdate(SupplierData):
    archived: bool = False
