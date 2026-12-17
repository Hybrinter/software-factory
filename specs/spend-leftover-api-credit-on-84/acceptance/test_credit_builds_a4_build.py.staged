# A4

from __future__ import annotations

import dataclasses
import datetime
import json
import os
import time
from pathlib import Path

import pytest

from conftest import CUBE
from factory import store as st
from factory.agents import AgentResult
from fakes import World, write


def _record(row: str, name: str, value: int | float, limit: int | float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if path:
        with Path(path).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "row": row, "name": name, "value": value, "limit": limit, "relation": relation,
            }) + "\n")


@pytest.mark.parametrize("park_claude", [False, True], ids=["unparked", "claude-parked"])
def test_credit_build(fx, tmp_path: Path, park_claude: bool) -> None:
    world = World(fx, tmp_path)
    world.daemon.config = dataclasses.replace(
        world.daemon.config, credit_builds_in_last_week=True,
    )
    world.agents.has_credit = True
    world.daemon.today = lambda: datetime.date(2026, 12, 28)

    quota_calls = 0
    orig_quota = world.agents.claude_quota

    def track_quota():
        nonlocal quota_calls
        quota_calls += 1
        return orig_quota()

    world.agents.claude_quota = track_quota

    if park_claude:
        world.store.park("claude", time.time() + 3600, "usage window")

    def script(worktree: Path) -> AgentResult:
        write({"src/calc/cube.sh": CUBE})(worktree)
        return AgentResult(
            "claude", "sonnet", ok=True, outcome="done",
            summary="Built it.", text="Built it.", cost_usd=1.25,
        )

    world.agents.builds = [script]
    world.run()

    builds = [r for r in world.store.runs() if r["stage"] == "build"]
    spent = world.store.credit_spent(0)
    run_cost = builds[0]["cost_usd"] if builds else None
    cost_err = abs((run_cost if run_cost is not None else -1.0) - 1.25)
    spent_err = abs(spent - 1.25)

    _record("A4", "run cost_usd absolute error", cost_err, 1e-9, "<=")
    _record("A4", "credit_spent absolute error", spent_err, 1e-9, "<=")

    assert world.state().state == st.MERGED
    assert len(world.agents.build_calls) == 1
    assert world.agents.build_calls[0].get("credit") is True
    assert world.agents.build_calls[0]["model"] == "sonnet"
    assert len(builds) == 1
    run = builds[0]
    assert run["stage"] == "build"
    assert run["attempt"] == 1
    assert run["harness"] == "claude-api"
    assert run["model"] == "sonnet"
    assert run_cost is not None and cost_err <= 1e-9
    assert spent_err <= 1e-9
    assert quota_calls == 0
