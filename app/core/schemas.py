import re
from datetime import date
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

type ShortText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00]+$"
    ),
]


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")


type DbId = Annotated[int, Field(gt=0, le=2147483647)]
type Quantity = Annotated[int, Field(strict=True, ge=0, le=2147483647)]
type Offset = Annotated[int, Field(ge=0, le=2147483647)]
type PageSize = Annotated[int, Field(ge=1, le=100)]


def exact_day(value: object) -> object:
    if type(value) is date or (
        isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value)
    ):
        return value
    raise ValueError("Укажите полный день в формате ГГГГ-ММ-ДД.")


type CalendarDay = Annotated[date, BeforeValidator(exact_day)]
