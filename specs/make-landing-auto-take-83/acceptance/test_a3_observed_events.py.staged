# A3

from __future__ import annotations

import json
import os
import time

from factory.service import GateService
from fakes import TARGET


def _record(name: str, value: int | float, limit: int | float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "row": "A3", "name": name, "value": value, "limit": limit, "relation": relation,
            }) + "\n")


class _StubGitHub:
    def __init__(self, pulls: list[dict], issues: list[dict]) -> None:
        self._pulls = pulls
        self._issues = issues

    def pages(self, path: str) -> list[dict]:
        if path == "/pulls?state=closed&base=trunk":
            return list(self._pulls)
        if path == "/issues?state=all&labels=escaped":
            return list(self._issues)
        raise AssertionError(f"unexpected path: {path}")


def test_a3(fx, tmp_path) -> None:
    first = fx.commit("trunk", "trunk", {"docs/notes.md": "v2\n"}, "update notes")
    revert_sha = fx.commit(
        "trunk",
        "trunk",
        {"docs/notes.md": "notes\n"},
        f'Revert "update notes"\n\nThis reverts commit {first}.\n',
    )
    revert_at = fx.repo.text("show", "-s", "--format=%cI", revert_sha)

    gate = GateService.__new__(GateService)
    gate.config = TARGET
    gate.state = tmp_path
    gate.mirror = fx.repo
    gate.runners = []

    gate.append({
        "at": "2026-01-03T10:00:00Z",
        "repo": TARGET.repo,
        "target": TARGET.name,
        "pr": 11,
        "kind": "acceptance",
        "slug": "beta",
        "state": "green",
        "merged": True,
    })
    gate.append({
        "at": "2026-01-01T10:00:00Z",
        "repo": TARGET.repo,
        "target": "other",
        "pr": 500,
        "kind": "acceptance",
        "slug": "gamma",
        "state": "green",
        "merged": True,
    })

    pulls = [
        {
            "number": 10,
            "base": {"ref": "trunk"},
            "head": {"ref": "feat/alpha"},
            "merged_at": None,
            "closed_at": "2026-01-02T10:00:00Z",
            "body": "",
        },
        {
            "number": 11,
            "base": {"ref": "trunk"},
            "head": {"ref": "feat/beta"},
            "merged_at": "2026-01-03T10:00:00Z",
            "closed_at": "2026-01-03T10:00:00Z",
            "body": (
                "- [x] problem <!-- factory:sample pr=42 -->\n"
                "- [ ] fine <!-- factory:sample pr=42 -->\n"
            ),
        },
    ]
    issues = [
        {
            "number": 20,
            "title": "Regression after #11",
            "body": "Broken since #11.",
            "created_at": "2026-01-04T10:00:00Z",
        },
        {
            "number": 21,
            "title": "Regression after #500",
            "body": "Only #500 is involved.",
            "created_at": "2026-01-04T11:00:00Z",
        },
    ]
    gate.github = _StubGitHub(pulls, issues)

    first_added = gate.observe()
    second_added = gate.observe()
    stored = [r for r in gate.records() if r.get("kind") == "landing"]
    other_target_entries = [r for r in stored if r.get("ref") == "#21"]

    _record("entries on first call", len(first_added), 4, "==")
    _record("entries on second call", len(second_added), 0, "==")
    _record("entries for other target issue", len(other_target_entries), 0, "==")

    assert len(first_added) == 4
    assert len(second_added) == 0
    assert len(other_target_entries) == 0
    assert len(stored) == 4

    by_key = {(r["event"], r["ref"]): r for r in stored}
    assert set(by_key) == {
        ("rejected", "#10"),
        ("problem", "#11:#42"),
        ("escaped", "#20"),
        ("reverted", revert_sha),
    }

    for entry in stored:
        assert entry["kind"] == "landing"
        assert entry["repo"] == TARGET.repo
        assert entry["target"] == TARGET.name
        time.strptime(entry["at"], "%Y-%m-%dT%H:%M:%S%z")
        time.strptime(entry["seen"], "%Y-%m-%dT%H:%M:%S%z")

    assert by_key[("rejected", "#10")]["at"] == "2026-01-02T10:00:00Z"
    assert by_key[("rejected", "#10")]["slug"] == "alpha"
    assert by_key[("escaped", "#20")]["at"] == "2026-01-04T10:00:00Z"
    assert by_key[("escaped", "#20")]["slug"] is None
    assert by_key[("reverted", revert_sha)]["at"] == revert_at
    assert by_key[("reverted", revert_sha)]["slug"] is None
