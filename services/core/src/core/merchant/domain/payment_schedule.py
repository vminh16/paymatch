"""Business dates for payment schedules chosen by core."""

from datetime import date, timedelta


def automatic_payment_date(proposed: date, *, today: date) -> date:
    # shortcut: Vietnamese public holidays are not handled; add a holiday calendar when required.
    if proposed.weekday() >= 5:
        return max(proposed - timedelta(days=proposed.weekday() - 4), today)
    return proposed
