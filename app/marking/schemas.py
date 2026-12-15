from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.core.schemas import CalendarDay, Command, DbId, ShortText
from app.marking.codes import parse_sgtin


class Notification(Command):
    external_id: ShortText
    sender_place: ShortText
    recipient_place: ShortText
    invoice_number: Annotated[
        str, Field(min_length=1, max_length=500, pattern=r"^[^\x00]+$")
    ]
    invoice_date: CalendarDay
    sgtins: Annotated[list[str], Field(min_length=1)]

    @field_validator("sgtins")
    @classmethod
    def check_codes(cls, codes: list[str]) -> list[str]:
        if any(parse_sgtin(code) != code for code in codes) or len(set(codes)) != len(
            codes
        ):
            raise ValueError("Нужен список уникальных канонических SGTIN.")
        return codes


class NotificationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    external_id: str
    receipt_id: int | None
    sgtins: list[str]


type MatchStatus = Literal[
    "matched", "waiting_xml", "ambiguous", "wrong_recipient", "closed"
]


class NotificationResult(NotificationRead):
    status: MatchStatus


class NotificationCheck(NotificationRead):
    missing_sgtins: list[str]
    unexpected_sgtins: list[str]


class Acceptance(Command):
    attempt_key: UUID
    receipt_id: DbId
    notification_external_id: ShortText
    sgtins: list[str]


class PackResult(Command):
    sgtin: str
    result: Literal["confirmed", "rejected"]


class ReceiptAnswer(Command):
    attempt_key: UUID
    result: Literal["confirmed", "rejected"]
    answered_at: AwareDatetime
    reason: ShortText | None = None
    sgtins: list[str] | None = None
    items: list[PackResult] | None = None

    @model_validator(mode="after")
    def check_reason(self):
        if self.result == "rejected" and not self.reason:
            raise ValueError("Для отказа укажите причину.")
        return self


class Exchange(BaseModel):
    source: Literal["mdlp_simulator"] = "mdlp_simulator"
    status: Literal["not_required", "ready", "waiting", "confirmed", "rejected"]
    attempt_key: UUID | None = None
    answer: ReceiptAnswer | None = None
    diagnostic: str | None = None
