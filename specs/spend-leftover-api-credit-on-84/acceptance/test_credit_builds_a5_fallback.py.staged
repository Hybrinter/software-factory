# A5

from __future__ import annotations

import dataclasses
import datetime
import json
import os
import time
from pathlib import Path

from conftest import CUBE, Fixture
from factory import store as st
from factory.agents import AgentResult
from fakes import World, write

GOOD = write({"src/calc/cube.sh": CUBE})


def _record(row: str, name: str, value: int | float, limit: int | float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if path:
        with Path(path).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "row": row, "name": name, "value": value, "limit": limit, "relation": relation,
            }) + "\n")


def _new_world(tmp_path: Path, name: str, *, enable: bool = True) -> World:
    root = tmp_path / name
    world = World(Fixture(root / "repo"), root / "work")
    if enable:
        world.daemon.config = dataclasses.replace(
            world.daemon.config, credit_builds_in_last_week=True, credit_monthly_usd=50.0,
        )
    world.agents.has_credit = True
    world.daemon.today = lambda: datetime.date(2026, 12, 28)
    return world


def _check_single_attempt(world: World, expected_model: str) -> None:
    world.agents.builds = [GOOD]
    world.store.park("claude", time.time() + 3600, "window")
    world.run()
    assert len(world.agents.build_calls) == 0
    assert world.state().state == st.READY

    world.store.park("claude", time.time() - 1, "reset")
    world.run()
    assert world.state().state == st.MERGED
    assert len(world.agents.build_calls) == 1
    call = world.agents.build_calls[0]
    assert "credit" not in call
    assert call["model"] == expected_model
    builds = [r for r in world.store.runs() if r["stage"] == "build"]
    assert len(builds) == 1
    assert builds[0]["harness"] == "claude"
    assert builds[0]["model"] == expected_model


def test_fallback_cases(tmp_path: Path) -> None:
    passed = 0
    failures: list[str] = []

    def run_case(name: str, fn) -> None:
        nonlocal passed
        try:
            fn()
            passed += 1
        except AssertionError as err:
            failures.append(f"{name}: {err}")

    def case_default_config() -> None:
        world = _new_world(tmp_path, "default_config", enable=False)
        assert world.daemon.config.credit_builds_in_last_week is False
        _check_single_attempt(world, "sonnet")

    def case_outside_window() -> None:
        world = _new_world(tmp_path, "outside_window")
        world.daemon.today = lambda: datetime.date(2026, 12, 24)
        _check_single_attempt(world, "sonnet")

    def case_credit_parked() -> None:
        world = _new_world(tmp_path, "credit_parked")
        world.store.park("claude-api", time.time() + 3600, "spent")
        _check_single_attempt(world, "sonnet")

    def case_reserve_reached() -> None:
        world = _new_world(tmp_path, "reserve_reached")
        prior = world.store.start_run("fix", "other", "x", "review", 1, "claude-api", "sonnet")
        world.store.finish_run(
            prior, ok=True, outcome="pass", failure=None, summary="", seconds=1.0,
            cost_usd=40.01, usage={}, quota_before=None, quota_after=None, log=None,
        )
        _check_single_attempt(world, "sonnet")

    def case_no_key() -> None:
        world = _new_world(tmp_path, "no_key")
        world.agents.has_credit = False
        _check_single_attempt(world, "sonnet")

    def case_core_component() -> None:
        world = _new_world(tmp_path, "core_component")
        plan = world.fx.repo.read("feat/cube", "specs/cube/plan.yaml").decode()
        updated = plan.replace("rows: [A1]}", "rows: [A1], class: core}")
        assert "class: core" in updated
        world.commit("feat/cube", {"specs/cube/plan.yaml": updated}, "core")
        _check_single_attempt(world, "opus")

    def case_second_attempt() -> None:
        world = _new_world(tmp_path, "second_attempt")
        world.agents.builds = [
            AgentResult(
                "claude", "sonnet", ok=False, failure="error", summary="boom", cost_usd=0.5,
            ),
            GOOD,
        ]
        assert world.daemon.step() is True
        assert len(world.agents.build_calls) == 1
        assert world.agents.build_calls[0].get("credit") is True
        assert world.state().attempts == 1
        assert world.state().state == st.READY

        world.store.park("claude", time.time() + 3600, "window")
        world.run()
        assert len(world.agents.build_calls) == 1

        world.store.park("claude", time.time() - 1, "reset")
        world.run()
        assert world.state().state == st.MERGED
        assert len(world.agents.build_calls) == 2
        second_call = world.agents.build_calls[1]
        assert "credit" not in second_call
        assert second_call["model"] == "opus"
        builds = [r for r in world.store.runs() if r["stage"] == "build"]
        assert len(builds) == 2
        assert builds[0]["harness"] == "claude-api" and builds[0]["attempt"] == 1
        assert builds[1]["harness"] == "claude"
        assert builds[1]["model"] == "opus"
        assert builds[1]["attempt"] == 2

    cases = [
        ("default_config", case_default_config),
        ("outside_window", case_outside_window),
        ("credit_parked", case_credit_parked),
        ("reserve_reached", case_reserve_reached),
        ("no_key", case_no_key),
        ("core_component", case_core_component),
        ("second_attempt", case_second_attempt),
    ]
    for name, fn in cases:
        run_case(name, fn)

    _record("A5", "fallback cases", passed, 7, "==")
    assert not failures, "\n".join(failures)
    assert passed == 7
