# A2

from __future__ import annotations

import calendar
import datetime
import json
import os
from pathlib import Path


def _record(row: str, name: str, value: int | float, limit: int | float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if path:
        with Path(path).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "row": row, "name": name, "value": value, "limit": limit, "relation": relation,
            }) + "\n")


def test_last_week_and_policy() -> None:
    from factory import credit

    boundary_dates = [
        (datetime.date(2026, 12, 24), False),
        (datetime.date(2026, 12, 25), True),
        (datetime.date(2027, 2, 21), False),
        (datetime.date(2027, 2, 22), True),
        (datetime.date(2028, 2, 22), False),
        (datetime.date(2028, 2, 23), True),
    ]
    mismatches: list[tuple[datetime.date, bool, bool]] = []
    for day, expected in boundary_dates:
        got = credit.in_last_week(day)
        if got is not expected:
            mismatches.append((day, got, expected))

    month_counts: list[int] = []
    for year in (2027, 2028):
        for month in range(1, 13):
            days_in_month = calendar.monthrange(year, month)[1]
            count = 0
            for day_num in range(1, days_in_month + 1):
                day = datetime.date(year, month, day_num)
                expected = day_num > days_in_month - 7
                got = credit.in_last_week(day)
                if got:
                    count += 1
                if got is not expected:
                    mismatches.append((day, got, expected))
            month_counts.append(count)

    _record("A2", "min matching days per month", min(month_counts), 7, "==")
    _record("A2", "max matching days per month", max(month_counts), 7, "==")
    assert not mismatches, mismatches[:5]

    qualifying = [
        cents / 100
        for cents in range(0, 2001)
        if credit.build_on_credit(
            enabled=True,
            day=datetime.date(2026, 12, 28),
            klass="routine",
            attempt=1,
            spent_usd=round(50.0 - cents / 100, 2),
            monthly_usd=50.0,
        )
    ]
    if qualifying:
        _record("A2", "minimum qualifying reserve usd", min(qualifying), 10.0, "==")

    base = {
        "enabled": True,
        "day": datetime.date(2026, 12, 28),
        "klass": "routine",
        "attempt": 1,
        "spent_usd": 40.0,
        "monthly_usd": 50.0,
    }
    assert credit.build_on_credit(**base) is True
    assert credit.build_on_credit(**{**base, "spent_usd": 40.01}) is False
    assert credit.build_on_credit(**{**base, "klass": "core"}) is False
    assert credit.build_on_credit(**{**base, "attempt": 2}) is False
    assert credit.build_on_credit(**{**base, "enabled": False}) is False
    assert credit.build_on_credit(**{**base, "day": datetime.date(2026, 12, 24)}) is False
