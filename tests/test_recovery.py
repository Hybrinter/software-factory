"""Stopping the daemon anywhere and starting it again (design section 3, phase 4).

Every place where the daemon changes something outside its own memory is a boundary:
a call to GitHub, a push, a gate run, an agent run, a commit to its database, a save
of a draft. A test here runs a whole request, stops the daemon dead at one boundary,
starts a new daemon on what is left, and lets it finish. The end must be the end of a
run that was never stopped: the same trunk, the same pull requests, the same comments,
each once.

By default a spread of boundaries is tried, and every one just after a pull request is
opened or the gate has run. `FACTORY_CRASH_SWEEP=full` tries all of them; the factory's
own nightly check does that.
"""

from __future__ import annotations

import os
import re
from contextlib import contextmanager
from pathlib import Path

import pytest

from conftest import Fixture
from factory import planning
from factory import store as st
from factory.daemon import Workshop
from fakes import FakeAgents, World, write
from test_pipeline import AMEND, C1, C1_PATH, C1_WRONG, FORM, GOOD, OBJECTION, PLAN, SLUG

HUB_CALLS = ("ensure_pr", "update_pr", "post_review", "comment", "label", "unlabel",
             "open_issue", "close_issue", "pin")
AGENT_CALLS = ("build", "review", "review_credit", "claude_task", "agy_task")
# Just after these, something exists on GitHub that the daemon has not written down.
ALWAYS = ("after ensure_pr", "after gate", "after push", "after post_review", "after comment",
          "after open_issue")
NOTE = re.compile(r"\n*<!-- factory:note [0-9a-f]+ -->")
FULL = os.environ.get("FACTORY_CRASH_SWEEP") == "full"


class Crash(BaseException):
    """The daemon's process is gone. Not an Exception: nothing in the daemon may catch it."""


class Fuse:
    """Counts boundaries, and stops the daemon at the ones in `plan`: the first number
    counts from the start, each later one from the stop before it."""

    def __init__(self) -> None:
        self.count = 0
        self.plan: list[int] = []
        self.labels: list[str] = []

    def set(self, *plan: int) -> None:
        self.count, self.plan, self.labels = 0, list(plan), []

    def hit(self, label: str) -> None:
        self.count += 1
        self.labels.append(label)
        if self.plan and self.count == self.plan[0]:
            self.plan.pop(0)
            self.count = 0
            raise Crash(label)


class Steady(FakeAgents):
    """Agents that answer from what they are shown and not from a queue, so that a run
    repeated after a stop gives the answer it gave the first time."""

    def __init__(self, wrong_check: bool = False) -> None:
        super().__init__()
        self.wrong_check = wrong_check

    def build(self, **kw):
        staged = kw["worktree"] / f"specs/{SLUG}/acceptance/test_c1.sh.staged"
        self.builds = [OBJECTION if staged.read_text() == C1_WRONG else GOOD]
        return super().build(**kw)

    def claude_task(self, **kw):
        answer = {"plan": PLAN, "decide": AMEND, "explore": explored}.get(
            kw["job"].split(".")[0])
        if answer is not None:
            self.tasks[kw["job"]] = [answer]
        return super().claude_task(**kw)

    def agy_task(self, **kw):
        wrong = self.wrong_check and "Compare with 27." not in kw["prompt"]
        self.tasks["acceptance"] = [write({C1_PATH: C1_WRONG if wrong else C1})]
        return super().agy_task(**kw)


def explored(kw) -> dict:
    """What the explorer does every time it is run: one file, and the same findings."""
    write({"explore/notes.md": "cube 3 is 27\n"})(kw["worktree"])
    return {"outcome": "findings", "summary": "It holds.", "findings": "- `explore/notes.md`",
            "followup": {"kind": "feature", "title": "Add cube", "what": "A cube function."}}


@pytest.fixture
def fuse(monkeypatch) -> Fuse:
    """A fuse on everything that is the same for every daemon: pushes, the database's
    commits and the drafts on disk."""
    fuse = Fuse()
    for owner, name in ((Workshop, "push"), (Workshop, "delete"), (planning.Draft, "save")):
        monkeypatch.setattr(owner, name, around(fuse, getattr(owner, name), name))
    saved = st.Store.atomic

    @contextmanager
    def atomic(store):
        outer = not store._depth
        with saved(store):
            yield
            if outer:
                fuse.hit("before commit")  # stopped here, nothing of the step is saved
        if outer:
            fuse.hit("after commit")

    monkeypatch.setattr(st.Store, "atomic", atomic)
    return fuse


def around(fuse: Fuse, call, name: str):
    def wrapped(*args, **kw):
        fuse.hit(f"before {name}")
        result = call(*args, **kw)
        fuse.hit(f"after {name}")
        return result
    return wrapped


def new_world(tmp: Path, fuse: Fuse, wrong_check: bool = False, kind: str = "feature") -> World:
    """A world with one request filed, and the fuse on its GitHub, gate and agents."""
    world = World(Fixture(tmp / "repo"), tmp, feature=False)
    world.hub.file(7, "Add cube", FORM.format(kind=kind))
    world.agents = Steady(wrong_check)
    for name in HUB_CALLS:
        setattr(world.hub, name, around(fuse, getattr(world.hub, name), name))
    for name in AGENT_CALLS:
        setattr(world.agents, name, around(fuse, getattr(world.agents, name), name))
    world.gate = around(fuse, world.gate, "gate")
    world.moves = 0
    world.daemon = world.start()
    return world


def owner(world: World, trunk_moves: bool) -> bool:
    """What the owner does when the factory has gone quiet: approve what is waiting,
    once. With `trunk_moves`, something else lands on the trunk before Gate 1."""
    request = world.store.request("fix", 7)
    waiting = [decision.pr for decision in world.store.decisions()
               if decision.state == st.D_OPEN and decision.pr]
    if request.state == st.R_BRIEF:
        waiting.append(request.brief_pr)
        if trunk_moves and not world.moves:
            world.commit("trunk", {"docs/notes.md": "the trunk moved\n"})
            world.moves += 1
    if request.state == st.R_ACCEPTANCE and request.acceptance_pr:
        waiting.append(request.acceptance_pr)
    acted = False
    for number in waiting:
        head = world.fx.repo.commit(f"refs/heads/{world.hub.pulls[number][0]}")
        if world.hub.approvals.get(number) != head:
            world.hub.approvals[number] = head
            acted = True
    return acted


def drive(world: World, trunk_moves: bool = False) -> int:
    """Run until the request is over, starting a new daemon whenever one is stopped.
    Returns how many times that happened."""
    stops = 0
    for _ in range(40):
        try:
            world.run()
        except Crash:
            stops += 1
            world.daemon = world.start()
            continue
        if not owner(world, trunk_moves):
            return stops
    raise AssertionError("the request never settled")


def picture(world: World) -> dict:
    """Everything about the end that the owner or the next request could see."""
    hub, repo = world.hub, world.fx.repo
    status = {n: "merged" if n in hub.merged else "closed" if n in hub.closed else "open"
              for n in hub.pulls}
    branches = repo.run("for-each-ref", "--format=%(refname:short)", "refs/heads").stdout.split()
    return {
        "request": world.store.request("fix", 7).state,
        "touches": [touch["kind"] for touch in world.store.touches("fix", SLUG)],
        "trunk": repo.run("rev-parse", "refs/heads/trunk^{tree}").stdout.strip(),
        "branches": sorted(branches),
        "pulls": sorted((*pair, status[n]) for n, pair in hub.pulls.items()),
        "comments": sorted((n, NOTE.sub("", body)) for n, body in hub.comments),
        "reviews": sorted((hub.pulls[n][0], body) for n, _sha, body in hub.reviews),
        "labels": sorted(hub.labels),
        "issues": sorted((i["title"], i["state"], *i["labels"]) for i in hub.issues.values()),
        "decisions": [(d.state, d.cause) for d in world.store.decisions()],
        "component": (world.state("cube", SLUG).state, world.state("cube", SLUG).attempts),
        "unsent": len(world.store.outgoing()),
    }


def differences(found: dict, wanted: dict) -> list[str]:
    return [f"{key}: {found[key]!r}, not {wanted[key]!r}" for key in wanted
            if found[key] != wanted[key]]


def points(labels: list[str]) -> list[int]:
    """Which boundaries to stop at: all of them, or a spread with the risky ones."""
    every = range(1, len(labels) + 1)
    if FULL:
        return list(every)
    spread = set(every[::max(1, len(labels) // 25)])
    return sorted(spread | {n for n in every if labels[n - 1] in ALWAYS})


def sweep(tmp: Path, fuse: Fuse, wanted_touches: list[str], **scenario) -> None:
    world_kw = {k: v for k, v in scenario.items() if k == "wrong_check"}
    drive_kw = {k: v for k, v in scenario.items() if k == "trunk_moves"}
    fuse.set()
    whole = new_world(tmp / "whole", fuse, **world_kw)
    assert drive(whole, **drive_kw) == 0
    wanted, labels = picture(whole), list(fuse.labels)
    assert wanted["request"] == st.R_DONE and wanted["touches"] == wanted_touches, wanted
    assert wanted["unsent"] == 0
    failed = []
    for n in points(labels):
        fuse.set(n)
        world = new_world(tmp / f"stop-{n}", fuse, **world_kw)
        try:
            stops = drive(world, **drive_kw)
            wrong = differences(picture(world), wanted)
        except Exception as err:  # the restarted daemon itself failed
            stops, wrong = 1, [f"{type(err).__name__}: {err}"]
        if stops != 1 or wrong:
            failed.append(f"stopped {labels[n - 1]} (boundary {n} of {len(labels)}, "
                          f"{stops} stop(s)):\n    " + "\n    ".join(wrong))
    assert not failed, "\n".join(failed)


# -- a stop anywhere ---------------------------------------------------------------------


def test_a_feature_survives_a_stop_at_any_boundary(tmp_path, fuse):
    sweep(tmp_path, fuse, ["gate1", "gate2"])


def test_a_decision_survives_a_stop_at_any_boundary(tmp_path, fuse):
    sweep(tmp_path, fuse, ["gate1", "decision", "gate2"], wrong_check=True)


def test_a_sync_with_the_trunk_survives_a_stop_at_any_boundary(tmp_path, fuse):
    sweep(tmp_path, fuse, ["gate1", "gate2"], trunk_moves=True)


def test_an_exploration_survives_a_stop_at_any_boundary(tmp_path, fuse):
    """An exploration has no pull request to find its way back by, so what its agent
    found is kept on disk until the reply is saved."""
    def seen(world: World) -> dict:
        hub, repo = world.hub, world.fx.repo
        branches = repo.run("for-each-ref", "--format=%(refname:short)", "refs/heads").stdout
        return {"request": world.store.request("fix", 7).state,
                "branches": sorted(branches.split()),
                "scratch": world.read(f"work/{SLUG}/explore", "explore/notes.md"),
                "comments": sorted((n, NOTE.sub("", body)) for n, body in hub.comments),
                "issues": sorted((i["title"], i["state"]) for i in hub.issues.values()),
                "pulls": len(hub.pulls), "unsent": len(world.store.outgoing())}

    fuse.set()
    whole = new_world(tmp_path / "whole", fuse, kind="explore")
    assert drive(whole) == 0
    wanted, labels = seen(whole), list(fuse.labels)
    assert wanted["request"] == st.R_DONE and wanted["scratch"] == "cube 3 is 27\n", wanted
    assert wanted["pulls"] == 0 and len(wanted["comments"]) == 1 and wanted["unsent"] == 0
    failed = []
    for n in range(1, len(labels) + 1):  # few enough to stop at every one
        fuse.set(n)
        world = new_world(tmp_path / f"stop-{n}", fuse, kind="explore")
        stops = drive(world)
        wrong = differences(seen(world), wanted)
        # Once the answer is kept, which it is before the scratch branch is pushed, a new
        # daemon replies from it and does not run the agent again.
        if n > labels.index("before push") and len(world.agents.calls("explore")) != 1:
            wrong.append("the explorer was run again")
        if stops != 1 or wrong:
            failed.append(f"stopped {labels[n - 1]} (boundary {n} of {len(labels)}, "
                          f"{stops} stop(s)): {wrong}")
    assert not failed, "\n".join(failed)


def test_two_stops_in_a_row_lose_nothing(tmp_path, fuse):
    """The second stop comes while the new daemon is still catching up."""
    fuse.set()
    whole = new_world(tmp_path / "whole", fuse)
    drive(whole)
    wanted, total = picture(whole), len(fuse.labels)
    failed = []
    for first in range(5, total, max(1, total // (40 if FULL else 8))):
        for second in (1, 3, 9):
            fuse.set(first, second)
            world = new_world(tmp_path / f"stop-{first}-{second}", fuse)
            stops = drive(world)
            wrong = differences(picture(world), wanted)
            if stops != 2 or wrong:
                failed.append(f"stops at {first} then {second} more ({stops} stops): {wrong}")
    assert not failed, "\n".join(failed)
