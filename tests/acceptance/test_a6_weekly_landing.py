# A6

from __future__ import annotations

import datetime
import json
import os

from factory import report
from factory import store as st


def _record(name: str, value: int | float, limit: int | float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "row": "A6", "name": name, "value": value, "limit": limit, "relation": relation,
            }) + "\n")


def _acceptances(target: str, count: int, start_pr: int) -> list[dict]:
    base_time = datetime.datetime(2026, 1, 25, 12, 0, tzinfo=datetime.UTC)
    entries = []
    for i in range(count):
        at = (base_time + datetime.timedelta(days=i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        entries.append({
            "at": at,
            "repo": "o/r",
            "target": target,
            "pr": start_pr + i,
            "kind": "acceptance",
            "slug": f"{target}-{i}",
            "state": "green",
            "merged": True,
        })
    return entries


def test_a6() -> None:
    start = datetime.datetime(2026, 2, 1, 0, 0, tzinfo=datetime.UTC).timestamp()
    end = datetime.datetime(2026, 2, 8, 0, 0, tzinfo=datetime.UTC).timestamp()
    store = st.Store(":memory:")
    records = _acceptances("alpha", 12, 1) + _acceptances("beta", 7, 101)

    measured = report.measure(store, records, ["alpha", "beta"], start, end)
    text = report.weekly(store, records, ["alpha", "beta"], start, end)

    landing = measured.get("landing") or {}
    if "alpha" in landing and "beta" in landing:
        _record("alpha clean acceptances", landing["alpha"]["clean"], 12, "==")
        _record("beta clean acceptances", landing["beta"]["clean"], 7, "==")

    assert measured.get("landing") == {
        "alpha": {"clean": 12, "needed": 10, "earned": True},
        "beta": {"clean": 7, "needed": 10, "earned": False},
    }

    assert "### Landing" in text
    after_heading = text.split("### Landing", 1)[1]
    section = after_heading.split("\n### ", 1)[0]
    lines = [line.strip() for line in section.splitlines() if line.strip()]
    assert "| Target | Consecutive clean acceptances | Automatic landing |" in lines
    assert "| `alpha` | 12 | earned |" in lines
    assert "| `beta` | 7 | not yet: 10 needed |" in lines
    data_rows = [
        line for line in lines
        if line.startswith("|")
        and not line.startswith("| Target |")
        and not line.startswith("| ---")
    ]
    assert len(data_rows) == 2
