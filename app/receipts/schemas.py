from typing import Annotated

from pydantic import Field

from app.core.schemas import CalendarDay, Command, DbId, Quantity, ShortText
from app.documents.models import ScanResult
from app.documents.schemas import DocumentRead, Revision


class Imported(DocumentRead):
    file_version: int


class Allocation(Command):
    number: ShortText | None = None
    expiry: CalendarDay | None = None
    accepted: Annotated[Quantity, Field(gt=0)]


class Scan(Command):
    raw: Annotated[str, Field(max_length=512, pattern=r"^[^\x00]*$")]
    result: ScanResult
    lot_index: Annotated[int, Field(ge=0, strict=True)] | None = None
    reason: ShortText | None = None


class LineCheck(Command):
    line_id: DbId
    product_id: DbId | None = None
    presented: Quantity
    accepted: Quantity
    reason: ShortText | None = None
    lots: list[Allocation] | None = None
    scans: list[Scan] = Field(default_factory=list)


class ReceiptChecks(Revision):
    lines: Annotated[list[LineCheck], Field(min_length=1)]
