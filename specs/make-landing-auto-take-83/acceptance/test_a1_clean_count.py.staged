# A1

from __future__ import annotations

import json
import os

from factory.gate import LANDING_RESETS, standing


def _record(name: str, value: int | float, limit: int | float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "row": "A1", "name": name, "value": value, "limit": limit, "relation": relation,
            }) + "\n")


def _at(minute: int) -> str:
    return f"2026-01-01T00:{minute:02d}:00Z"


def _acceptance(pr: int, minute: int, *, merged: bool = True, state: str = "green") -> dict:
    return {
        "at": _at(minute),
        "repo": "o/r",
        "target": "fix",
        "pr": pr,
        "kind": "acceptance",
        "slug": f"feat-{pr}",
        "state": state,
        "merged": merged,
    }


def _reset(event: str, minute: int, ref: str) -> dict:
    return {
        "at": _at(minute),
        "seen": _at(minute),
        "repo": "o/r",
        "target": "fix",
        "kind": "landing",
        "event": event,
        "ref": ref,
        "slug": None,
    }


def test_a1() -> None:
    events = ("rejected", "reverted", "escaped", "problem")
    ten = [_acceptance(i, i) for i in range(1, 11)]
    eleven = [*ten, _acceptance(11, 11)]
    nine_plus_unmerged = [*ten[:9], _acceptance(99, 12, merged=False)]

    s9 = standing(nine_plus_unmerged, target="fix")
    s10 = standing(ten, target="fix")
    s11 = standing(eleven, target="fix")

    after_reset: dict[str, object] = {}
    after_two: dict[str, object] = {}
    for event in events:
        reset_entry = _reset(event, 20, f"ref-{event}")
        after_reset[event] = standing([*ten, reset_entry], target="fix")
        more = [_acceptance(201, 21), _acceptance(202, 22)]
        after_two[event] = standing([*ten, reset_entry, *more], target="fix")

    multi = [
        _acceptance(1, 1),
        _acceptance(2, 2),
        _reset("rejected", 3, "#10"),
        _acceptance(3, 4),
        _acceptance(4, 5),
        _acceptance(5, 6),
        _reset("escaped", 7, "#20"),
        _acceptance(6, 8),
        _acceptance(7, 9),
    ]
    s_multi = standing(multi, target="fix")

    _record("clean at 10 acceptances", s10.clean, 10, "==")
    _record("clean at 9 acceptances", s9.clean, 9, "==")
    _record("max clean after reset", max(s.clean for s in after_reset.values()), 0, "==")
    _record("min clean after 2 more", min(s.clean for s in after_two.values()), 2, "==")

    assert set(events) == set(LANDING_RESETS)
    assert s9.clean == 9 and s9.earned is False
    assert s10.clean == 10 and s10.earned is True
    assert s11.clean == 11 and s11.earned is True
    for event in events:
        s0 = after_reset[event]
        s2 = after_two[event]
        assert s0.clean == 0 and s0.earned is False
        assert s0.reset is not None and s0.reset["event"] == event
        assert s2.clean == 2 and s2.earned is False
    assert s_multi.clean == 2 and s_multi.earned is False
    assert s_multi.reset is not None and s_multi.reset["event"] == "escaped"
