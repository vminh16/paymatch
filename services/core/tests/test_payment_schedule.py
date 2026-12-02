from datetime import date

import pytest

from core.merchant.domain.payment_schedule import automatic_payment_date


def test_saturday_payment_moves_to_previous_friday():
    assert automatic_payment_date(date(2026, 11, 28), today=date(2026, 11, 26)) == date(2026, 11, 27)


@pytest.mark.parametrize(
    ("proposed", "today", "expected"),
    [
        (date(2026, 11, 29), date(2026, 11, 26), date(2026, 11, 27)),
        (date(2026, 11, 26), date(2026, 11, 26), date(2026, 11, 26)),
        (date(2026, 11, 27), date(2026, 11, 26), date(2026, 11, 27)),
        (date(2026, 11, 25), date(2026, 11, 26), date(2026, 11, 25)),
        (date(2026, 11, 28), date(2026, 11, 30), date(2026, 11, 30)),
        (date(2026, 11, 29), date(2026, 11, 30), date(2026, 11, 30)),
        (date(2027, 1, 2), date(2026, 12, 30), date(2027, 1, 1)),
    ],
    ids=["sunday", "today", "friday", "past-weekday-unchanged", "past-friday-from-saturday", "past-friday-from-sunday", "year-boundary"],
)
def test_automatic_payment_dates(proposed, today, expected):
    assert automatic_payment_date(proposed, today=today) == expected
