# A8

from __future__ import annotations

import json
import os
from pathlib import Path

from conftest import Fixture
from factory import store as st
from fakes import World


def _record(name: str, value: int | float, limit: int | float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "row": "A8", "name": name, "value": value, "limit": limit, "relation": relation,
            }) + "\n")


def _run_landed(tmp_path: Path, name: str, *, approved: bool) -> tuple[str, int, str, str]:
    fixture = Fixture(tmp_path / f"repo-{name}")
    world = World(fixture, tmp_path / f"work-{name}")
    world.hub.file(7, "Add cube", "body")
    request = st.RequestState(
        "fix", 7, "cube", "feature", state=st.R_ACCEPTANCE, acceptance_pr=105
    )
    world.store.save_request(request)
    world.store.touch("fix", "cube", "gate1", "#100")

    head = fixture.feature
    if approved:
        world.hub.approvals[105] = head

    pull = {"state": "closed", "merged": True, "head": head, "body": ""}
    world.daemon.landed(request, pull)
    world.daemon.flush()

    saved = world.store.request("fix", 7)
    gate2_touches = sum(
        1 for touch in world.store.touches("fix", "cube") if touch["kind"] == "gate2"
    )
    return saved.state, gate2_touches, world.hub.said(7), world.hub.issues[7]["state"]


def test_a8(tmp_path: Path) -> None:
    state_unapproved, gate2_unapproved, msg_unapproved, issue_unapproved = _run_landed(
        tmp_path, "unapproved", approved=False
    )
    state_approved, gate2_approved, msg_approved, issue_approved = _run_landed(
        tmp_path, "approved", approved=True
    )

    _record("gate2 touches unapproved", gate2_unapproved, 0, "==")
    _record("gate2 touches approved", gate2_approved, 1, "==")

    assert state_unapproved == st.R_DONE
    assert issue_unapproved == "closed"
    assert gate2_unapproved == 0
    assert (
        "Landed on `trunk` by #105 without your approval (`landing: auto`). "
        "It took 1 action(s) from you: gate1."
    ) in msg_unapproved

    assert state_approved == st.R_DONE
    assert issue_approved == "closed"
    assert gate2_approved == 1
    assert "Landed on `trunk` by #105. It took 2 action(s) from you: gate1, gate2." in msg_approved
    assert "without your approval" not in msg_approved
