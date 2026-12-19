# A7

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from factory import report
from factory import store as st


def _record(row: str, name: str, value: int | float, limit: int | float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if path:
        with Path(path).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "row": row, "name": name, "value": value, "limit": limit, "relation": relation,
            }) + "\n")


def _make_week(*, with_credit: bool) -> tuple[st.Store, list[dict], float, float]:
    now = time.time()
    at = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now))
    start, end = now - 60, now + 60

    store = st.Store(":memory:")
    sub_id = store.start_run("fix", "feat", "sub_comp", "build", 1, "claude", "sonnet")
    store.finish_run(
        sub_id, ok=True, outcome="done", failure=None, summary="ok", seconds=60.0,
        cost_usd=0.80, usage={}, quota_before=None, quota_after=None, log=None,
    )
    records = [
        {"target": "fix", "slug": "feat", "component": "sub_comp",
         "kind": "component", "merged": True, "at": at},
    ]

    if with_credit:
        cred_id = store.start_run("fix", "feat", "cred_comp", "build", 1, "claude-api", "sonnet")
        store.finish_run(
            cred_id, ok=True, outcome="done", failure=None, summary="ok", seconds=60.0,
            cost_usd=1.50, usage={}, quota_before=None, quota_after=None, log=None,
        )
        records.append(
            {"target": "fix", "slug": "feat", "component": "cred_comp",
             "kind": "component", "merged": True, "at": at},
        )

    return store, records, start, end


def test_weekly_report_credit_builds() -> None:
    store, records, start, end = _make_week(with_credit=True)
    measured = report.measure(store, records, ["fix"], start, end)

    credit_stage = measured["stages"].get("build (API credit)")
    sub_stage = measured["stages"].get("build")

    _record("A7", "credit build stage runs", credit_stage["runs"] if credit_stage else 0, 1, "==")
    _record(
        "A7", "credit build stage usd",
        credit_stage["credit"] if credit_stage else 0.0, 1.5, "==",
    )
    _record("A7", "subscription build stage runs", sub_stage["runs"] if sub_stage else 0, 1, "==")
    _record(
        "A7", "subscription build stage credit usd",
        sub_stage["credit"] if sub_stage else -1.0, 0.0, "==",
    )

    assert credit_stage is not None
    assert credit_stage["runs"] == 1
    assert credit_stage["credit"] == 1.5
    assert sub_stage is not None
    assert sub_stage["runs"] == 1
    assert sub_stage["credit"] == 0

    weekly_lines = report.weekly(store, records, ["fix"], start, end).splitlines()
    quota_rows = [
        ln for ln in weekly_lines
        if ln.startswith("| build (API credit) | 1 |") and ln.endswith("$1.50 |")
    ]
    builder_rows = [
        ln for ln in weekly_lines
        if ln.startswith("| sonnet (API credit) | 1 | 100% | 1.0 |")
    ]
    assert len(quota_rows) == 1
    assert len(builder_rows) == 1

    sub_store, sub_records, sub_start, sub_end = _make_week(with_credit=False)
    sub_measured = report.measure(sub_store, sub_records, ["fix"], sub_start, sub_end)
    assert "build (API credit)" not in sub_measured["stages"]
    assert not any("(API credit)" in name for name in sub_measured["builders"])
