from datetime import date

import pytest

from app.core.dates import six_months_after


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        ("2026-08-31", "2027-02-28"),
        ("2027-08-31", "2028-02-29"),
        ("2027-08-30", "2028-02-29"),
        ("2026-08-28", "2027-02-28"),
        ("2028-02-29", "2028-08-29"),
        ("2026-10-31", "2027-04-30"),
        ("2026-12-07", "2027-06-07"),
    ],
)
def test_six_calendar_months(day, expected):
    assert six_months_after(date.fromisoformat(day)) == date.fromisoformat(expected)
