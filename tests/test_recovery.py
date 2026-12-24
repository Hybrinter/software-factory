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

import hashlib
import os
import pickle
import re
import shutil
import sys
import tempfile
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import pytest

from conftest import Fixture
from factory import planning
from factory import store as st
from factory.sides import Workshop
from fakes import FakeAgents, FakeHub, World, two_at_once, write
from test_changes import C1_LOUD, LOUD, SHOUT
from test_pipeline import AMEND, C1, C1_PATH, C1_WRONG, FORM, GOOD, OBJECTION, PLAN, SLUG
from test_staged import D1, D1_PATH, DBL, DESIGN, ONE, PLAN_TWO, TWO

HUB_CALLS = ("ensure_pr", "update_pr", "post_review", "comment", "label", "unlabel",
             "open_issue", "close_issue", "pin", "publish_page")
AGENT_CALLS = ("build", "review", "claude_task", "agy_task")
HUB_ATTRS = ("pulls", "titles", "bodies", "merged", "closed", "heads", "reviews",
             "comments", "labels", "issues", "approvals", "words", "clock", "pinned", "pages")
# Just after these, something exists on GitHub that the daemon has not written down.
ALWAYS = ("after ensure_pr", "after gate", "after push", "after post_review", "after comment",
          "after open_issue")
NOTE = re.compile(r"\n*<!-- factory:note [0-9a-f]+ -->")
FULL = os.environ.get("FACTORY_CRASH_SWEEP") == "full"
_WORKER_HOOKED = False
_WORKER_FUSE: Fuse | None = None


_nesting = threading.local()


def _enter() -> bool:
    """Whether this thread is entering its outermost `atomic()` block. The store's own
    depth counts every thread's."""
    _nesting.depth = getattr(_nesting, "depth", 0) + 1
    return _nesting.depth == 1


class Crash(BaseException):
    """The daemon's process is gone. Not an Exception: nothing in the daemon may catch it."""


class Fuse:
    """Counts boundaries, and stops the daemon at the ones in `plan`: the first number
    counts from the start, each later one from the stop before it."""

    def __init__(self) -> None:
        self.count = 0
        self.plan: list[int] = []
        self.labels: list[str] = []
        self.recorder: Recorder | None = None
        self.dead = False  # stopped, and no new daemon has started yet
        self.lock = threading.RLock()

    def set(self, *plan: int) -> None:
        self.count, self.plan, self.labels, self.dead = 0, list(plan), [], False

    def hit(self, label: str) -> None:
        with self.lock:
            if self.dead:  # the other threads of a stopped daemon do nothing more either
                raise Crash(label)
            self.count += 1
            self.labels.append(label)
            if self.recorder is not None:
                self.recorder.capture(self.count)
            if self.plan and self.count == self.plan[0]:
                self.plan.pop(0)
                self.count, self.dead = 0, True
                raise Crash(label)


def _dir_fingerprint(path: Path) -> bytes | None:
    if not path.exists():
        return None
    digest = hashlib.sha256()
    for root, dirs, files in os.walk(path):
        dirs.sort()
        folder = Path(root)
        for name in sorted(files):
            fp = folder / name
            rel = fp.relative_to(path).as_posix()
            digest.update(rel.encode("utf-8", "surrogateescape") + b"\0")
            if "/objects/" in f"/{rel}":
                continue
            try:
                if fp.is_symlink():
                    digest.update(b"L" + os.readlink(fp).encode("utf-8", "surrogateescape"))
                else:
                    digest.update(b"F" + fp.read_bytes())
            except OSError:
                digest.update(b"?")
    return digest.digest()


class Recorder:
    """Captures deduplicated crash checkpoints during a clean whole run."""

    def __init__(self, world: World, root: Path) -> None:
        self.world = world
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.committed_db: bytes = world.store.db.serialize()
        self.checkpoints: dict[int, dict] = {}
        self._gen = {"repo": 0, "mirror": 0, "state": 0}
        self._prev: dict[str, tuple[bytes | None, Path | None]] = {
            "repo": (None, None), "mirror": (None, None), "state": (None, None),
        }

    def _snap(self, key: str, src: Path) -> Path | None:
        fp = _dir_fingerprint(src)
        prev_fp, prev_path = self._prev[key]
        if fp is None:
            self._prev[key] = (None, None)
            return None
        if fp == prev_fp and prev_path is not None:
            return prev_path
        self._gen[key] += 1
        dest = self.root / f"{key}-{self._gen[key]}"
        shutil.copytree(src, dest, symlinks=True,  # git may be tidying up meanwhile
                        ignore=shutil.ignore_patterns("maintenance.lock"))
        self._prev[key] = (fp, dest)
        return dest

    def capture(self, index: int) -> None:
        world = self.world
        db_bytes = world.store.db.serialize() if world.store._depth == 0 else self.committed_db
        hub_state = {attr: getattr(world.hub, attr) for attr in HUB_ATTRS}
        self.checkpoints[index] = {
            "repo": self._snap("repo", world.fx.path),
            "mirror": self._snap("mirror", world.tmp / "mirror.git"),
            "state": self._snap("state", world.tmp / "state"),
            "db": db_bytes,
            "hub": pickle.dumps(hub_state),
            "records": pickle.dumps(world.records),
            "moves": world.moves,
            "claude_used": world.agents.claude_used,
            "explore_calls": len(world.agents.calls("explore")),
        }


class Steady(FakeAgents):
    """Agents that answer from what they are shown and not from a queue, so that a run
    repeated after a stop gives the answer it gave the first time."""

    def __init__(self, wrong_check: bool = False) -> None:
        super().__init__()
        self.wrong_check = wrong_check

    def build(self, **kw):
        if list((kw["worktree"] / "specs").glob("*/acceptance/test_d1.sh.staged")):
            self.builds = [write({"src/calc/dbl.sh": DBL})]
            return super().build(**kw)
        if (kw["worktree"] / f"specs/{SLUG}/design.md").exists():
            self.builds = [GOOD]
            return super().build(**kw)
        staged = kw["worktree"] / f"specs/{SLUG}/acceptance/test_c1.sh.staged"
        self.builds = [{C1_WRONG: OBJECTION, C1_LOUD: write({"src/calc/cube.sh": LOUD})}.get(
            staged.read_text(), GOOD)]
        return super().build(**kw)

    def claude_task(self, **kw):
        answer = {"plan": planned(kw["prompt"]), "decide": AMEND}.get(kw["job"])
        if answer is not None:
            self.tasks[kw["job"]] = [answer]
        return super().claude_task(**kw)

    def agy_task(self, **kw):
        self.tasks["council"] = [counselled(kw["prompt"])]
        wrong = self.wrong_check and "Compare with 27." not in kw["prompt"]
        self.tasks["acceptance"] = [write({D1_PATH: D1}) if D1_PATH in kw["prompt"] else write({
            C1_PATH: C1_WRONG if wrong else C1_LOUD if SHOUT["what"] in kw["prompt"] else C1})]
        self.tasks["explore"] = [explored]
        return super().agy_task(**kw)


TALK = "Ask me first."  # in a request whose planner asks twice before it writes the brief


LATER = "I may think again."  # in a request whose owner changes the finished work


def designed(prompt: str) -> dict:
    """A design whose owner asks about it and later changes it. Its first stage asks for
    another one before it can be planned."""
    asked = prompt.rpartition("## What the owner said about it")[2]
    if "Why two?" in asked and "outcome: reply" in prompt:
        return {"outcome": "reply", "reply": "One would be too large."}
    sound = "with integers" in prompt or "has to change first" in prompt
    late = ["Changed late."] if "Think again." in prompt else []
    return {**DESIGN, "assumptions": late, "changed": "It." if "Your previous draft" in prompt
            else "", "stages": [{**ONE, "delivers": "A cube, with integers."}
                                if sound else ONE, TWO]}


def planned(prompt: str) -> dict:
    if "the stages it is built in" in prompt:
        return designed(prompt)
    if "stage 2 of 2" in prompt:
        return PLAN_TWO
    if "stage 1 of 2" in prompt and "with integers" not in prompt:
        return {"outcome": "redesign", "reason": "It needs integers."}
    if "## What was approved" in prompt:
        return {"outcome": "reply", "reply": "It is 0."} if "And of 0?" in prompt else SHOUT
    if "## The council" in prompt or "Criticise both plans." in prompt:
        return counselled(prompt)
    if TALK not in prompt or "Second? The owner chose" in prompt:
        return PLAN
    text = "Second?" if "First? The owner chose" in prompt else "First?"
    return {**PLAN, "questions": [{"question": text, "options": ["yes", "no"],
                                   "default": "yes", "blocking": True}]}


def counselled(prompt: str) -> dict:
    """Two planners who each raise a point, ask the owner once, and never sign."""
    if "Criticise both plans." in prompt:
        return {"base": "A", "why": "Simpler.", "questions": [],
                "points": [{"of": "both", "what": "No zero.", "why": "It has a cube."}]}
    if "## The council" not in prompt:
        return PLAN
    if "Which cube? The owner chose" not in prompt:
        return {"outcome": "ask", "questions": [
            {"question": "Which cube?", "options": ["3", "4"], "default": "3"}]}
    if "This is the last turn" in prompt:
        return {"outcome": "split", "open": [
            {"question": "Zero?", "options": ["no", "yes"], "choice": "yes", "why": "Why not?",
             "about": "P1"}]}
    waiting = re.findall(r"^- (P\d+), .*\n  - \*\*Open", prompt, re.M)
    return {**PLAN, "summary": f"Cubes, after {len(waiting)} point(s) and "
                               f"{prompt.count('Not taken.')} refused.",
            "replies": [{"id": p, "taken": False, "why": "No need."} for p in waiting],
            "points": [{"what": "Too long.", "why": "It is one function."}]}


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
    for owner_cls, name in ((Workshop, "push"), (Workshop, "delete"), (planning.Draft, "save")):
        monkeypatch.setattr(owner_cls, name, around(fuse, getattr(owner_cls, name), name))
    saved = st.Store.atomic

    @contextmanager
    def atomic(store):
        outer = _enter()
        if outer and fuse.recorder is not None:
            fuse.recorder.committed_db = store.db.serialize()
        try:
            with saved(store):
                yield
                if outer:
                    fuse.hit("before commit")  # stopped here, nothing of the step is saved
        finally:
            _nesting.depth -= 1
        if outer:
            if fuse.recorder is not None:
                fuse.recorder.committed_db = store.db.serialize()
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


def new_world(tmp: Path, fuse: Fuse, wrong_check: bool = False, kind: str = "feature",
              talks: bool = False, council: bool = False, changes: bool = False) -> World:
    """A world with one request filed, and the fuse on its GitHub, gate and agents."""
    world = World(Fixture(tmp / "repo"), tmp, feature=False)
    body = FORM.format(kind=kind)
    if council:
        body += "\n### Council\n\n- [x] Plan this with a council\n"
    body = body.replace("Volumes.", TALK if talks else LATER if changes else "Volumes.")
    world.hub.file(7, "Add cube", body)
    world.agents = Steady(wrong_check)
    for name in HUB_CALLS:
        setattr(world.hub, name, around(fuse, getattr(world.hub, name), name))
    for name in AGENT_CALLS:
        setattr(world.agents, name, around(fuse, getattr(world.agents, name), name))
    world.gate = around(fuse, world.gate, "gate")
    world.moves, world.fuse = 0, fuse
    world.daemon = world.start()
    return world


def owner(world: World, trunk_moves: bool) -> bool:
    """What the owner does when the factory has gone quiet: approve what is waiting,
    once. With `trunk_moves`, something else lands on the trunk before Gate 1. One who
    talks answers two rounds of questions, the second with its defaults, and then changes
    the brief from the issue. One who thinks again changes the finished work, and then has a
    question about it. The owner of a staged request asks about its design, and changes it
    while its first stage waits for them."""
    request = world.store.request("fix", 7)
    if request.kind == "staged":
        return staged_owner(world, request)
    if "### Council" in world.hub.issues[7]["body"] and request.state == st.R_QUESTIONS:
        world.hub.say(7, "defaults")
        return True
    if TALK in world.hub.issues[7]["body"]:
        said = [body for _n, _at, body in world.hub.words]
        due = ["1b", "defaults"][len(said):][:1] if request.state == st.R_QUESTIONS \
            else ["Say more."] if request.state == st.R_BRIEF and len(said) == 2 else []
        if due:
            world.hub.say(7, due[0])
            return True
    if LATER in world.hub.issues[7]["body"] and request.state == st.R_ACCEPTANCE \
            and not any(d.state == st.D_OPEN for d in world.store.decisions()):
        due = ["Loud.", "And of 0?"][len(world.hub.words):][:1]
        if due:
            world.hub.say(7, due[0])
            return True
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


def staged_owner(world: World, request: st.RequestState) -> bool:
    waiting = [r for r in world.store.requests((st.R_BRIEF, st.R_ACCEPTANCE))]
    due = [("Why two?", request.state == st.R_BRIEF),
           ("Think again.", request.state == st.R_BUILDING and
            any(r.issue != 7 and r.state == st.R_BRIEF for r in waiting))]
    said = len(world.hub.words)
    if said < len(due) and due[said][1]:
        world.hub.say(7, due[said][0])
        return True
    acted = False
    for one in waiting:
        number = one.brief_pr if one.state == st.R_BRIEF else one.acceptance_pr
        head = world.fx.repo.commit(f"refs/heads/{world.hub.pulls[number][0]}")
        if world.hub.approvals.get(number) != head:
            world.hub.approvals[number], acted = head, True
    return acted


def drive(world: World, trunk_moves: bool = False) -> int:
    """Run until the request is over, starting a new daemon whenever one is stopped.
    Returns how many times that happened."""
    stops = 0
    for _ in range(40):
        try:
            world.run(max_steps=200)
        except Crash:
            stops += 1
            if world.fuse is not None:
                world.fuse.dead = False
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
        "pages": sorted((hub.pulls[n][0], *page[:2]) for n, page in hub.pages.items()),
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


def _install_worker_hooks() -> None:
    global _WORKER_HOOKED
    if _WORKER_HOOKED:
        return
    _WORKER_HOOKED = True

    def wrap_method(call, name: str):
        def wrapped(*args, **kw):
            if _WORKER_FUSE is not None:
                _WORKER_FUSE.hit(f"before {name}")
            result = call(*args, **kw)
            if _WORKER_FUSE is not None:
                _WORKER_FUSE.hit(f"after {name}")
            return result
        return wrapped

    for owner_cls, name in ((Workshop, "push"), (Workshop, "delete"), (planning.Draft, "save")):
        setattr(owner_cls, name, wrap_method(getattr(owner_cls, name), name))
    saved = st.Store.atomic

    @contextmanager
    def atomic(store):
        outer = _enter()
        try:
            with saved(store):
                yield
                if outer and _WORKER_FUSE is not None:
                    _WORKER_FUSE.hit("before commit")
        finally:
            _nesting.depth -= 1
        if outer and _WORKER_FUSE is not None:
            _WORKER_FUSE.hit("after commit")

    st.Store.atomic = atomic


def _restore_world(ckpt: dict, stop_dir: Path, wrong_check: bool,
                   second_fuse: Fuse | None = None) -> World:
    from factory.git import Repo

    repo_dir = stop_dir / "repo"
    if ckpt["repo"] is not None:
        shutil.copytree(ckpt["repo"], repo_dir, symlinks=True)
    if ckpt["mirror"] is not None:
        shutil.copytree(ckpt["mirror"], stop_dir / "mirror.git", symlinks=True)
    if ckpt["state"] is not None:
        shutil.copytree(ckpt["state"], stop_dir / "state", symlinks=True)

    fx = Fixture.__new__(Fixture)
    fx.path = repo_dir
    fx.data_root = stop_dir / "data"
    fx.repo = Repo(repo_dir)
    fx.trunk = fx.repo.commit("refs/heads/trunk")
    fx.feature = fx.repo.commit("refs/heads/feature") if (
        repo_dir / ".git" / "refs" / "heads" / "feature").is_file() else fx.trunk

    world = World.__new__(World)
    world.fx = fx
    world.tmp = stop_dir
    world.store = st.Store(":memory:")
    world.store.db.deserialize(ckpt["db"])
    world.hub = FakeHub()
    for attr, val in pickle.loads(ckpt["hub"]).items():
        setattr(world.hub, attr, val)
    world.hub.tips = lambda branch: fx.repo.commit(f"refs/heads/{branch}")
    world.agents = Steady(wrong_check)
    world.agents.claude_used = ckpt["claude_used"]
    world.gate_calls = 0
    world.records = pickle.loads(ckpt["records"])
    world.nightly_results = []
    world.moves, world.fuse = ckpt["moves"], second_fuse

    if second_fuse is not None:
        for name in HUB_CALLS:
            setattr(world.hub, name, around(second_fuse, getattr(world.hub, name), name))
        for name in AGENT_CALLS:
            setattr(world.agents, name, around(second_fuse, getattr(world.agents, name), name))
        world.gate = around(second_fuse, world.gate, "gate")

    world.daemon = world.start()
    return world


def _close_world_repos(world: World) -> None:
    world.fx.repo.close()
    for workshop, _hub in world.daemon._cache.values():
        workshop.repo.close()


def _seen_explore(world: World) -> dict:
    hub, repo = world.hub, world.fx.repo
    branches = repo.run("for-each-ref", "--format=%(refname:short)", "refs/heads").stdout
    return {"request": world.store.request("fix", 7).state,
            "branches": sorted(branches.split()),
            "scratch": world.read(f"work/{SLUG}/explore", "explore/notes.md"),
            "comments": sorted((n, NOTE.sub("", body)) for n, body in hub.comments),
            "issues": sorted((i["title"], i["state"]) for i in hub.issues.values()),
            "pulls": len(hub.pulls), "unsent": len(world.store.outgoing())}


def _run_stop_task(args: tuple) -> tuple[int, str, int, list[str]]:
    global _WORKER_FUSE
    root = Path(__file__).resolve().parent.parent
    for folder in (str(root / "src"), str(root / "tests")):
        if folder not in sys.path:
            sys.path.insert(0, folder)
    n, label, ckpt, wanted, wrong_check, trunk_moves, mode, after_push = args
    _WORKER_FUSE = None
    with tempfile.TemporaryDirectory(prefix=f"factory-stop-{n}-") as td:
        world = _restore_world(ckpt, Path(td), wrong_check)
        try:
            stops = 1 + drive(world, trunk_moves=trunk_moves)
            if mode == "explore":
                wrong = differences(_seen_explore(world), wanted)
                total_explore = ckpt["explore_calls"] + len(world.agents.calls("explore"))
                if after_push and total_explore != 1:
                    wrong.append("the explorer was run again")
            else:
                wrong = differences(picture(world), wanted)
        except Exception as err:
            stops, wrong = 1, [f"{type(err).__name__}: {err}"]
        finally:
            _close_world_repos(world)
    return n, label, stops, wrong


def _run_two_stops_task(args: tuple) -> tuple[int, int, int, list[str]]:
    global _WORKER_FUSE
    root = Path(__file__).resolve().parent.parent
    for folder in (str(root / "src"), str(root / "tests")):
        if folder not in sys.path:
            sys.path.insert(0, folder)
    first, second, ckpt, wanted = args
    _install_worker_hooks()
    second_fuse = Fuse()
    second_fuse.set(second)
    _WORKER_FUSE = second_fuse
    with tempfile.TemporaryDirectory(prefix=f"factory-stop-{first}-{second}-") as td:
        world = _restore_world(ckpt, Path(td), False, second_fuse=second_fuse)
        try:
            stops = 1 + drive(world)
            wrong = differences(picture(world), wanted)
        except Exception as err:
            stops, wrong = 2, [f"{type(err).__name__}: {err}"]
        finally:
            _WORKER_FUSE = None
            _close_world_repos(world)
    return first, second, stops, wrong


def _dispatch_tasks(fn, tasks: list) -> list:
    if len(tasks) <= 4:
        return [fn(task) for task in tasks]
    workers = min(os.cpu_count() or 2, 4, len(tasks))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(fn, tasks, chunksize=max(1, len(tasks) // (workers * 4))))


def sweep(tmp: Path, fuse: Fuse, wanted_touches: list[str], **scenario) -> None:
    world_kw = {k: v for k, v in scenario.items()
                if k in ("wrong_check", "talks", "council", "changes", "kind")}
    drive_kw = {k: v for k, v in scenario.items() if k == "trunk_moves"}
    fuse.set()
    whole = new_world(tmp / "whole", fuse, **world_kw)
    recorder = Recorder(whole, tmp / "ckpts")
    fuse.recorder = recorder
    try:
        assert drive(whole, **drive_kw) == 0
    finally:
        fuse.recorder = None
    wanted, labels = picture(whole), list(fuse.labels)
    assert wanted["request"] == st.R_DONE and wanted["touches"] == wanted_touches, wanted
    assert wanted["unsent"] == 0
    _close_world_repos(whole)
    targets = points(labels)
    tasks = [(n, labels[n - 1], recorder.checkpoints[n], wanted,
              world_kw.get("wrong_check", False), drive_kw.get("trunk_moves", False),
              "feature", False) for n in targets]
    failed = []
    for n, label, stops, wrong in _dispatch_tasks(_run_stop_task, tasks):
        if stops != 1 or wrong:
            failed.append(f"stopped {label} (boundary {n} of {len(labels)}, "
                          f"{stops} stop(s)):\n    " + "\n    ".join(wrong))
    assert not failed, "\n".join(failed)


# -- a stop anywhere ---------------------------------------------------------------------


def test_a_feature_survives_a_stop_at_any_boundary(tmp_path, fuse):
    sweep(tmp_path, fuse, ["gate1", "gate2"])


def test_a_decision_survives_a_stop_at_any_boundary(tmp_path, fuse):
    sweep(tmp_path, fuse, ["gate1", "decision", "gate2"], wrong_check=True)


def test_a_sync_with_the_trunk_survives_a_stop_at_any_boundary(tmp_path, fuse):
    sweep(tmp_path, fuse, ["gate1", "gate2"], trunk_moves=True)


def test_what_the_owner_says_survives_a_stop_at_any_boundary(tmp_path, fuse):
    sweep(tmp_path, fuse, ["answer", "answer", "revision", "gate1", "gate2"], talks=True)


def test_a_change_to_finished_work_survives_a_stop_at_any_boundary(tmp_path, fuse):
    sweep(tmp_path, fuse, ["gate1", "change", "change", "change", "gate2"], changes=True)


def test_a_council_survives_a_stop_at_any_boundary(tmp_path, fuse):
    sweep(tmp_path, fuse, ["answer", "answer", "gate1", "gate2"], council=True)


def test_a_staged_request_survives_a_stop_at_any_boundary(tmp_path, fuse):
    sweep(tmp_path, fuse, ["revision", "gate1", "gate1", "revision", "gate1"], kind="staged")


def test_an_exploration_survives_a_stop_at_any_boundary(tmp_path, fuse):
    """An exploration has no pull request to find its way back by, so what its agent
    found is kept on disk until the reply is saved."""
    fuse.set()
    whole = new_world(tmp_path / "whole", fuse, kind="explore")
    recorder = Recorder(whole, tmp_path / "ckpts")
    fuse.recorder = recorder
    try:
        assert drive(whole) == 0
    finally:
        fuse.recorder = None
    wanted, labels = _seen_explore(whole), list(fuse.labels)
    assert wanted["request"] == st.R_DONE and wanted["scratch"] == "cube 3 is 27\n", wanted
    assert wanted["pulls"] == 0 and wanted["unsent"] == 0
    assert [body[:9] for _n, body in wanted["comments"]] == ["**Finding", "Exploring"]
    _close_world_repos(whole)
    push_idx = labels.index("before push")
    tasks = [(n, labels[n - 1], recorder.checkpoints[n], wanted, False, False,
              "explore", n > push_idx) for n in range(1, len(labels) + 1)]
    failed = []
    for n, label, stops, wrong in _dispatch_tasks(_run_stop_task, tasks):
        if stops != 1 or wrong:
            failed.append(f"stopped {label} (boundary {n} of {len(labels)}, "
                          f"{stops} stop(s)): {wrong}")
    assert not failed, "\n".join(failed)


def test_two_stops_in_a_row_lose_nothing(tmp_path, fuse):
    """The second stop comes while the new daemon is still catching up."""
    fuse.set()
    whole = new_world(tmp_path / "whole", fuse)
    recorder = Recorder(whole, tmp_path / "ckpts")
    fuse.recorder = recorder
    try:
        drive(whole)
    finally:
        fuse.recorder = None
    wanted, total = picture(whole), len(fuse.labels)
    _close_world_repos(whole)
    tasks = [
        (first, second, recorder.checkpoints[first], wanted)
        for first in range(5, total, max(1, total // (40 if FULL else 8)))
        for second in (1, 3, 9)
    ]
    failed = []
    for first, second, stops, wrong in _dispatch_tasks(_run_two_stops_task, tasks):
        if stops != 2 or wrong:
            failed.append(f"stops at {first} then {second} more ({stops} stops): {wrong}")
    assert not failed, "\n".join(failed)


def test_live_fuse_stop_and_restart_without_checkpoint(tmp_path, fuse):
    """End-to-end synchronous Fuse crash and restart without checkpoints."""
    fuse.set()
    whole = new_world(tmp_path / "whole", fuse)
    assert drive(whole) == 0
    wanted, labels = picture(whole), list(fuse.labels)
    for target_label in ("after ensure_pr", "before commit", "after gate"):
        n = labels.index(target_label) + 1
        fuse.set(n)
        world = new_world(tmp_path / f"live-{n}", fuse)
        assert drive(world) == 1
        assert differences(picture(world), wanted) == []
        _close_world_repos(world)
    _close_world_repos(whole)


def test_a_stop_with_two_components_in_flight_loses_and_repeats_nothing(tmp_path, fuse):
    """Two builders run at the same time and the daemon stops at a boundary of either.
    Threads interleave differently in each run, so every boundary is a valid place to
    stop and the ends are compared by what they hold, not by the order it came in."""
    def run(name: str, stop_at: int | None) -> tuple[int, int, dict, list[str]]:
        fuse.set()
        started: set[str] = set()

        def together(component: str) -> None:
            """Hold the first builds until both have started, so that they overlap."""
            started.add(component)
            while len(started) < 2 and not fuse.dead and not stops:
                time.sleep(0.005)

        stops = in_flight = 0
        world = two_at_once(Fixture(tmp_path / name / "repo"), tmp_path / name, together)
        for call in HUB_CALLS:
            setattr(world.hub, call, around(fuse, getattr(world.hub, call), call))
        for call in ("build", "review"):
            setattr(world.agents, call, around(fuse, getattr(world.agents, call), call))
        world.gate = around(fuse, world.gate, "gate")
        world.daemon = world.start()
        fuse.set(*([stop_at] if stop_at else []))
        while True:
            try:
                world.run()
                break
            except Crash:
                stops += 1
                in_flight = len(world.store.unfinished_runs())
                fuse.dead = False
                world.daemon = world.start()
        labels = list(fuse.labels)
        hub, repo = world.hub, world.fx.repo
        assert len(hub.reviews) == len({(n, sha) for n, sha, _body in hub.reviews})
        assert all(run["finished_at"] for run in world.store.runs())
        branches = repo.run("for-each-ref", "--format=%(refname:short)", "refs/heads").stdout
        end = {
            "components": sorted((c.component, c.state, c.attempts, c.blocks)
                                 for c in world.store.components("fix", "par")),
            "pulls": sorted((*pair, n in hub.merged) for n, pair in hub.pulls.items()),
            "branches": sorted(branches.split()),
            "tree": repo.run("rev-parse", "refs/heads/feat/par^{tree}").stdout.strip(),
            "unsent": len(world.store.outgoing())}
        _close_world_repos(world)
        return stops, in_flight, end, labels

    _none, _zero, wanted, labels = run("whole", None)
    assert [c[1:] for c in wanted["components"]] == [(st.MERGED, 1, 0)] * 2
    assert len(wanted["pulls"]) == 2 and all(p[2] for p in wanted["pulls"])
    overlapped, failed = 0, []
    # Neither first build returns before both have started, so in every run the second
    # "before build" is the same boundary, and both builds are going there and just after.
    both = max(n for n, label in enumerate(labels, 1) if label == "before build")
    spread = set(range(1, len(labels) + 1, 1 if FULL else max(1, len(labels) // 12)))
    for n in sorted(spread | {both, both + 1}):
        stops, in_flight, end, _labels = run(f"stop-{n}", n)
        overlapped += in_flight == 2
        if stops > 1 or differences(end, wanted):
            failed.append(f"stopped at {n} ({stops} stop(s)): {differences(end, wanted)}")
    assert not failed, "\n".join(failed)
    assert overlapped  # some of the stops did cut off both
