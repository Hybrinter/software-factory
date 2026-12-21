# A6

from __future__ import annotations

import dataclasses
import datetime
import time
from pathlib import Path

import pytest

from conftest import CUBE
from factory import store as st
from factory.agents import AgentResult
from fakes import World, write


def _next_month(local: time.struct_time) -> tuple[int, int]:
    return (local.tm_year + 1, 1) if local.tm_mon == 12 else (local.tm_year, local.tm_mon + 1)


@pytest.mark.parametrize("failure", ["credit", "usage_limit"])
def test_credit_failure_fallback(fx, tmp_path: Path, failure: str) -> None:
    world = World(fx, tmp_path)
    world.daemon.config = dataclasses.replace(
        world.daemon.config, credit_builds_in_last_week=True,
    )
    world.agents.has_credit = True
    world.daemon.today = lambda: datetime.date(2026, 12, 28)
    world.agents.builds = [
        AgentResult("claude", "sonnet", ok=False, failure=failure, summary="credit spent"),
        write({"src/calc/cube.sh": CUBE}),
    ]

    before_local = time.localtime()
    assert world.daemon.step() is True
    after_local = time.localtime()

    parked = world.store.parked("claude-api")
    assert parked is not None
    until, _reason = parked
    until_local = time.localtime(until)
    assert until > time.time()
    assert until_local.tm_mday == 1
    assert (until_local.tm_year, until_local.tm_mon) in {
        _next_month(before_local),
        _next_month(after_local),
    }
    assert world.store.parked("claude") is None
    assert world.state().attempts == 0
    assert world.state().state == st.READY
    assert len(world.agents.build_calls) == 1
    assert world.agents.build_calls[0].get("credit") is True

    assert world.daemon.step() is True
    assert len(world.agents.build_calls) == 2
    assert "credit" not in world.agents.build_calls[1]
    assert world.agents.build_calls[1]["model"] == "sonnet"

    world.run()
    assert world.state().state == st.MERGED
    assert world.state().attempts == 1
    builds = [r for r in world.store.runs() if r["stage"] == "build"]
    assert [(r["harness"], r["attempt"]) for r in builds] == [
        ("claude-api", 1),
        ("claude", 1),
    ]
