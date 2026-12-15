from calendar import monthrange
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.core.errors import AppError

WAREHOUSE_ZONE = ZoneInfo("Europe/Moscow")


def warehouse_now() -> datetime:
    return datetime.now(WAREHOUSE_ZONE)


def six_months_after(day: date) -> date:
    month_index = day.month - 1 + 6
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def local_period(date_from: date, date_to: date):
    if date_to < date_from:
        raise AppError("invalid_period", "Конец периода раньше начала.", "date_to")
    start = (
        datetime.min.replace(tzinfo=UTC)
        if date_from == date.min
        else datetime.combine(date_from, time.min, WAREHOUSE_ZONE).astimezone(UTC)
    )
    end = (
        None
        if date_to == date.max
        else datetime.combine(
            date_to + timedelta(days=1), time.min, WAREHOUSE_ZONE
        ).astimezone(UTC)
    )
    return start, end
