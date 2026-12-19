"""When a build may run on the API credit (pure, no I/O)."""

from __future__ import annotations

import calendar
import datetime

BUILD_RESERVE_USD: float = 10.0


def in_last_week(day: datetime.date) -> bool:
    """True in the last seven days of the calendar month."""
    return day.day > calendar.monthrange(day.year, day.month)[1] - 7


def build_on_credit(*, enabled: bool, day: datetime.date, klass: str, attempt: int,
                    spent_usd: float, monthly_usd: float) -> bool:
    return bool(enabled and klass == "routine" and attempt == 1 and in_last_week(day)
                and monthly_usd - spent_usd >= BUILD_RESERVE_USD)
