from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.cash.models import CashStatus, CheckType
from app.catalog.schemas import ExternalCode
from app.core.schemas import Command, DbId, Quantity, ShortText


class CheckLine(Command):
    product_code: ExternalCode
    quantity: Annotated[Quantity, Field(gt=0)]
    sgtins: list[ExternalCode] = Field(default_factory=list)


class Check(Command):
    id: ShortText
    type: CheckType
    occurred_at: AwareDatetime
    sale_id: ShortText | None = None
    lines: Annotated[list[CheckLine], Field(min_length=1)]

    @field_validator("occurred_at", mode="before")
    @classmethod
    def timestamp_with_offset(cls, value):
        if not isinstance(value, str) or ":" not in value:
            raise ValueError("Укажите дату и время со смещением.")
        return value

    @model_validator(mode="after")
    def sale_reference(self):
        if (self.type == CheckType.PAYBACK) != (self.sale_id is not None):
            raise ValueError("Ссылка sale_id требуется только для возврата.")
        return self


class EventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    source: Literal["evotor_simulator"] = "evotor_simulator"
    id: int
    external_id: str
    type: CheckType
    sale_id: str | None
    received_at: datetime
    status: CashStatus
    reason: str | None
    problem_line: int | None
    document_id: int | None
    retried_by: int | None
    retried_at: datetime | None


class ReturnCandidate(BaseModel):
    sale_line_id: int
    lot_id: int
    series: str | None
    expiry: date | None
    receipt_id: int
    sold: int
    returned: int
    remaining: int


class ReturnOptions(BaseModel):
    line: int
    product_id: int
    sale_document_id: int
    candidates: list[ReturnCandidate]


class EventDetail(EventRead):
    payload: dict
    return_options: list[ReturnOptions] = Field(default_factory=list)


type ReturnId = Annotated[DbId, Field(strict=True)]


class ReturnChoice(Command):
    line: ReturnId
    sale_line_id: ReturnId
    lot_id: ReturnId
    reason: ShortText


class ReturnAllocation(Command):
    sale_line_id: ReturnId
    lot_id: ReturnId
    quantity: Annotated[Quantity, Field(gt=0)]


class SplitReturnChoice(Command):
    line: ReturnId
    reason: ShortText
    allocations: Annotated[list[ReturnAllocation], Field(min_length=1)]

    @model_validator(mode="after")
    def unique_allocations(self):
        pairs = {(part.sale_line_id, part.lot_id) for part in self.allocations}
        if len(pairs) != len(self.allocations):
            raise ValueError("Повторное распределение по строке продажи и партии.")
        return self


type ReturnResolution = ReturnChoice | SplitReturnChoice


class Retry(Command):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"choices": []},
                {
                    "choices": [
                        {
                            "line": 1,
                            "sale_line_id": 381,
                            "lot_id": 11,
                            "reason": "Проверена исходная партия",
                        }
                    ]
                },
                {
                    "choices": [
                        {
                            "line": 1,
                            "reason": "Проверены серии и исходная продажа",
                            "allocations": [
                                {"sale_line_id": 381, "lot_id": 11, "quantity": 3},
                                {"sale_line_id": 381, "lot_id": 12, "quantity": 2},
                            ],
                        }
                    ]
                },
            ]
        }
    )
    choices: list[ReturnResolution] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_lines(self):
        if len({c.line for c in self.choices}) != len(self.choices):
            raise ValueError("Повторное уточнение строки.")
        return self
