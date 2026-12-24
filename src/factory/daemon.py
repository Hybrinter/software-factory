"""`factoryd`: the loop that turns a request into work landed on the trunk (design
sections 2.1 and 2.6).

Deterministic code, not an agent. It takes each request through planning to the brief
the owner approves (`pipeline.py`), builds the approved plan's components, raises
decisions when only the owner can move one on (`decisions.py`), and brings the finished
feature to the owner for acceptance (`landing.py`). This module holds the loop, which
starts every piece of work there is, and what the steps share. Each component, in
dependency order, moves through the steps in `building.py`:

    ready   -> a builder run in a container; the daemon commits and pushes the result
    gate    -> the gate judges the pull request and merges it if it is green
    review  -> the reviewer reads the change, once the checks have passed
    merged, or decision when only the owner can move it on

Agents hold no GitHub credential. The daemon pushes their commits and posts their
text through the agent App, and searches both for credentials first. It does not
hold the gate's key: it runs the gate as a separate command.

It can be stopped at any moment (design section 2.6.2). Every step first does what is
safe to do twice (push a commit, find or open a pull request, ask the gate) and then
saves, in one transaction, where the work now stands together with anything it has to
tell the owner. What it has to tell is sent afterwards, each message with a hidden
marker, so a message is neither lost nor posted twice.
"""

from __future__ import annotations

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.parse
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from pathlib import Path

from factory import store as st
from factory.announcing import ANNOUNCEMENT, AnnounceSteps
from factory.asking import AskingSteps
from factory.building import DEFAULT_PARK_SECONDS, BuildSteps
from factory.changes import ChangeSteps
from factory.config import Config, RepoConfig
from factory.contract import ContractError
from factory.council import CouncilSteps
from factory.credentials import Scanner
from factory.decisions import DecisionSteps
from factory.explore import ExploreSteps
from factory.gate import read_contract, read_plan
from factory.github import Client, GitHubError
from factory.landing import LandingSteps
from factory.live import PROGRESS_ENV, Live
from factory.onboard import OnboardSteps
from factory.pipeline import CheckSteps, RequestSteps
from factory.plan import PlanError
from factory.runner import PodmanRunner, data_problem
from factory.sandbox import Mount
from factory.sides import Feature, Hub, Workshop, bot_identity
from factory.staging import StagingSteps
from factory.upkeep import UpkeepSteps

VENDORS = {"claude": "Claude", "agy": "Google"}
LOW_QUOTA = 0.02  # park a vendor when less than this share of a window is left
AGY_QUOTA_CACHE_SECONDS = 30.0
OUTBOX_TRIES = 20  # times a message is tried before it is given up
STUCK_AFTER = 3  # errors in a row on one piece of work before the owner is told
SESSION = "daemon"  # labels the containers a daemon started, so the next start can clear them


def transient(err: BaseException) -> bool:
    """An error that says the network or GitHub is unavailable, not that anything is
    wrong with one piece of work."""
    if isinstance(err, GitHubError):
        return err.status >= 500 or err.status in (403, 429)
    return isinstance(err, (urllib.error.URLError, TimeoutError, ConnectionError))


class Daemon(RequestSteps, AskingSteps, ChangeSteps, CouncilSteps, CheckSteps, BuildSteps,
             DecisionSteps, LandingSteps, AnnounceSteps, UpkeepSteps, ExploreSteps,
             OnboardSteps, StagingSteps):
    clock = staticmethod(time.time)

    def __init__(self, config: Config, store: st.Store, agents, *, scanner: Scanner,
                 state_root: Path, hubs=None, workshops=None, gate=None, images=None,
                 runners=None, nightly=None, housekeeping=None, log=print,
                 concurrency: int = 2, fetch_interval: float = 0.0,
                 live: Live | None = None) -> None:
        """`hubs(target)` and `workshops(target)` build the GitHub and git sides for a
        target; `gate(target, pr)` returns the gate's decision as a dict; `images(repo,
        contract, trusted)` names the container image an agent runs in; `runners(repo,
        contract, trusted)` gives what runs a check on a tree; `nightly(target, slugs)`
        runs the nightly stage and returns what it found; `housekeeping()` clears what a
        stopped daemon left on the host. All have real defaults and are replaced in tests.
        `live` is told what is going on, for the status page."""
        self.config, self.store, self.agents, self.scanner = config, store, agents, scanner
        self.state_root = state_root
        self._hubs, self._workshops = hubs, workshops
        self._judge = gate or self._run_gate
        self.live = live or Live()
        self._images = images or (lambda repo, contract, trusted:
                                  PodmanRunner(repo, contract, trusted).image())
        self._runners = runners or PodmanRunner
        self._nightly = nightly or self._run_nightly
        self._housekeeping = housekeeping
        self._log = log
        self.concurrency = max(1, concurrency)
        self.fetch_interval = max(0.0, float(fetch_interval))
        self._sides_lock = threading.Lock()
        self._progress = threading.local()  # where the gate this thread starts notes its checks
        self._held_lock = threading.Lock()
        self._agy_quota_lock = threading.Lock()
        self._agy_quota_cache: tuple[float, dict | None, object] | None = None
        self._fetch_lock = threading.Lock()
        self._repo_locks: dict[str, threading.Lock] = {}
        self._last_fetch: dict[str, float] = {}
        self._cache: dict[str, tuple[Workshop, Hub]] = {}
        self._held: dict[str, tuple[int, float]] = {}  # work that erred: count, retry time
        # In tests an error in a step is a failure. Running for real, it is recorded,
        # the work is held back for a while, and everything else carries on.
        self.strict = False
        self.today = datetime.date.today

    # -- plumbing --------------------------------------------------------------------
    def say(self, text: str, state: st.ComponentState | None = None) -> None:
        where = f"{state.target}/{state.slug}/{state.component}: " if state else ""
        self._log(f"{time.strftime('%H:%M:%S')} {where}{text}")
        self.store.event(state.target if state else None, state.slug if state else None,
                         state.component if state else None, text)

    def discard(self, path: Path) -> None:
        """Delete a scratch directory an agent container may have written into."""
        shutil.rmtree(path, ignore_errors=True)
        if path.exists():  # files owned by another id inside the container's namespace
            subprocess.run(["podman", "unshare", "rm", "-rf", str(path)], capture_output=True)

    def data_mounts(self, target: RepoConfig, contract) -> tuple[Mount, ...]:
        """The repository's data directories as an agent's container sees them: the same
        files, at the same paths and as read-only, as the gate's checks will see."""
        wrong = data_problem(contract, target.data_dir(),
                             self.state_root / "data-hashes.json")
        if wrong:
            raise RuntimeError(f"{target.name}: {wrong}. `factory data check --target "
                               f"{target.name}` says what is expected where.")
        return tuple(Mount(target.data_dir() / mount.path, f"/work/{mount.path.rstrip('/')}")
                     for mount in contract.environment.data)

    def sides(self, target: RepoConfig) -> tuple[Workshop, Hub]:
        with self._sides_lock:
            if target.name not in self._cache:
                self._cache[target.name] = (self._workshops(target), self._hubs(target))
            return self._cache[target.name]

    def _gate(self, target: RepoConfig, number: int) -> dict:
        self._progress.gated = True
        with self._watched("gate", target=target.name, pr=number):
            return self._judge(target, number)

    @contextmanager
    def _watched(self, what: str, **detail):
        """Show the status page what a process of the gate's is doing."""
        with self.live.doing(what, **detail) as progress:
            self._progress.path = progress
            try:
                yield
            finally:
                self._progress.path = None

    def _gate_command(self, *args: str, timeout: int) -> dict:
        """Run the gate as its own process: the daemon never loads the gate's key."""
        env = dict(os.environ)
        env.setdefault("FACTORY_CHECK_WORKERS", str(self.config.check_workers))
        env.pop(PROGRESS_ENV, None)
        if progress := getattr(self._progress, "path", None):
            env[PROGRESS_ENV] = progress
        if self.config.path:
            env["FACTORY_CONFIG"] = str(self.config.path)
        done = subprocess.run([sys.executable, "-m", "factory.cli", "gate", *args, "--json"],
                              capture_output=True, text=True, env=env, timeout=timeout)
        try:
            return json.loads(done.stdout.strip().splitlines()[-1])
        except (IndexError, json.JSONDecodeError):
            return {"state": "error", "reasons": [(done.stderr or done.stdout)[-500:].strip()]}

    def _run_gate(self, target: RepoConfig, number: int) -> dict:
        return self._gate_command("run", "--target", target.name, "--pr", str(number),
                                  timeout=4 * 3600)

    def _run_nightly(self, target: RepoConfig, slugs: list[str]) -> dict:
        args = [arg for slug in slugs for arg in ("--slug", slug)]
        with self._watched("nightly", target=target.name):
            return self._gate_command("nightly", "--target", target.name, *args,
                                      timeout=12 * 3600)

    # -- telling the owner -------------------------------------------------------------
    def flush(self) -> None:
        """Do on GitHub what has been saved as still to do, oldest first. Whatever
        cannot be done now is tried again on the next step."""
        for item in self.store.outgoing():
            if item.target not in self.config.targets:
                continue  # a retired target; it goes out if the target comes back
            hub = self.sides(self.config.target(item.target))[1]
            try:
                result = self.deliver(hub, item)
            except Exception as err:
                if self.strict or not transient(err):
                    raise
                self._log(f"GitHub could not be reached; {item.action} on #{item.number} waits")
                return
            if result is None and item.attempted + 1 >= OUTBOX_TRIES:
                result = "given up"
                self.store.incident("error", f"could not {item.action} on #{item.number} "
                                    f"after {OUTBOX_TRIES} tries")
            if result is None:
                return  # keep the order: nothing later goes out before this
            self.store.delivered(item, result)

    def deliver(self, hub: Hub, item: st.Outgoing) -> str | None:
        """Do one thing. A comment or an issue carries a hidden marker; if the call may
        already have arrived, GitHub is asked for the marker before trying again."""
        if item.action == "comment":
            if item.attempted and (at := hub.find_comment(item.number, item.marker)):
                return at
            self.store.attempted(item)
            return hub.comment(item.number, f"{item.body}\n\n{item.marker}")
        if item.action == "issue":
            labels = list(item.extra.get("labels") or [])
            if item.attempted and labels and (found := hub.find_issue(item.marker, labels[0])):
                return f"#{found}"
            self.store.attempted(item)
            number = hub.open_issue(str(item.extra.get("title", "")),
                                    f"{item.body}\n\n{item.marker}", labels)
            return f"#{number}" if number else None
        self.store.attempted(item)
        if item.action == "label":
            hub.label(item.number, item.body)
        elif item.action == "unlabel":
            hub.unlabel(item.number, item.body)
        elif item.action == "close":
            hub.close_issue(item.number)
        return "done"

    # -- starting again ------------------------------------------------------------------
    def recover(self) -> None:
        """What a daemon does when it starts: close the records of runs that were cut
        off, and clear what they left on the host. Everything else is found again from
        GitHub, step by step, because each step looks before it acts."""
        cut = self.store.interrupt_runs()
        cleared = self._housekeeping() if self._housekeeping else 0
        for run in cut:
            self._log(f"{run['target']}/{run['slug']}: the {run['stage']} run with "
                      f"{run['model']} was cut off; it does not count as an attempt")
        self.store.incident("start", json.dumps({
            "interrupted": [f"{r['stage']}:{r['slug']}:{r['component']}" for r in cut],
            "cleared": cleared, "revision": os.environ.get("FACTORY_REVISION", "")}))
        for name, what in self.retired().items():
            detail = f"{name} is not in factory.yaml, so its unfinished work waits: {what}"
            self.store.incident("error", detail)
            self._log(detail)

    def retired(self) -> dict[str, str]:
        """Unfinished work of targets that are no longer in `factory.yaml`, by target."""
        work = [(r.target, r.slug) for r in self.store.requests(st.R_ACTIVE)]
        work += [(i.target, f"a message for #{i.number}") for i in self.store.outgoing()]
        found: dict[str, list[str]] = {}
        for target, what in work:
            if target not in self.config.targets and what not in found.setdefault(target, []):
                found[target].append(what)
        return {target: ", ".join(what)[:300] for target, what in found.items()}

    def guarded(self, key: str, action, issue: tuple[str, int] | None = None) -> bool:
        """Run one piece of work's step. If it raises, the error is recorded and that
        work is held back for a while, so one request cannot stop the others. After a
        few errors in a row the owner is told on the request."""
        with self._held_lock:
            held = self._held.get(key)
        if held and held[1] > time.monotonic():
            return False
        try:
            moved = action()
        except Exception as err:
            if self.strict or transient(err):
                raise
            with self._held_lock:
                prev = self._held.get(key)
                count = (prev[0] if prev else 0) + 1
                self._held[key] = (count, time.monotonic() + min(60 * 2 ** count, 3600))
            detail = f"{type(err).__name__}: {err}"[:600]
            where = traceback.format_exc(limit=-3)[-1200:]
            self._log(f"{time.strftime('%H:%M:%S')} {key}: error in a step ({detail}); "
                      f"held back, try {count}")
            with self.store.atomic():
                self.store.incident("error", f"{key}: {detail}\n{where}")
                if count == STUCK_AFTER and issue and not self.scanner.scan(detail, "an error"):
                    self.store.queue(issue[0], "comment", issue[1], (
                        "The factory keeps hitting an internal error on this request and is "
                        f"still retrying, more slowly each time:\n\n> {detail}\n\nNothing is "
                        "lost. If it does not clear, the factory's own code needs a fix."))
            return False
        with self._held_lock:
            self._held.pop(key, None)
        return moved

    def load_feature(self, target: RepoConfig, slug: str) -> Feature | None:
        workshop, _hub = self.sides(target)
        tip = workshop.tip(target.feature_branch(slug))
        if tip is None:
            return None
        try:
            contract = read_contract(workshop.repo, tip)
            plan = read_plan(workshop.repo, tip, slug, contract) if contract else None
        except (ContractError, PlanError):
            return None
        if plan is None:
            return None  # the brief has not merged yet
        brief = workshop.repo.read(tip, f"specs/{slug}/brief.md") or b""
        return Feature(target, slug, tip, contract, plan, brief.decode("utf-8", "replace"))

    def promoted(self, feature: Feature, component: str) -> bool:
        """Whether GitHub already holds this component: each of its acceptance checks
        sits at its final path on the feature branch, identical to the approved copy."""
        rows = feature.plan.promoted_by(component)
        repo = self.sides(feature.target)[0].repo
        return bool(rows) and all(
            (final := repo.entry_at(feature.tip, row.final)) is not None
            and (staged := repo.entry_at(feature.tip, row.staged)) is not None
            and final[1] == staged[1] for row in rows)

    # -- agent runs other than builds and reviews --------------------------------------
    def _finish(self, run_id: int, result) -> None:
        self.store.finish_run(
            run_id, ok=result.ok, outcome=result.outcome, failure=result.failure,
            summary=result.summary, seconds=result.seconds, cost_usd=result.cost_usd,
            usage=result.usage, quota_before=result.quota_before,
            quota_after=result.quota_after, log=result.log)

    def agent_ready(self, harness: str) -> tuple[bool, dict | None]:
        """Whether a run on this vendor may start, and the usage windows as they stand
        when the vendor tells them beforehand."""
        if harness == "agy":
            return self.agy_ready()
        return self.store.parked(harness) is None, None

    def settle(self, run_id: int, harness: str, before: dict | None, result) -> bool:
        """Record a finished run and what it used. False when it met the vendor's usage
        limit, which parks that vendor's queue."""
        limited = result.failure == "usage_limit"
        if harness == "agy":
            result.quota_before = before
            if limited:
                with self._agy_quota_lock:
                    self._agy_quota_cache = None
            elif self.config.measure_quota:
                result.quota_after = self._cached_agy_quota(fresh=True)
        elif self.config.measure_quota and not limited and result.quota_after is None:
            result.quota_after = self.agents.claude_quota()
        self._finish(run_id, result)
        if limited:
            until = result.resets_at or time.time() + DEFAULT_PARK_SECONDS
            if harness == "agy":
                until = ((before or {}).get("five_hour") or {}).get("resets_at") or until
            self.store.park(harness, until, result.summary or "usage limit")
            self._log(f"{VENDORS[harness]}'s usage limit is reached; parked until "
                      f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(until))}")
        return not limited

    def run_agent(self, target: str, slug: str, component: str, stage: str, *, prompt: str,
                  schema: dict, outcomes=None, worktree: Path | None = None,
                  tools: str | None = None, attempt: int = 1, job: str | None = None, **extra):
        """One run that answers in a schema, on whichever vendor the stage is routed to,
        recorded like any other run. None when that vendor's queue is parked, or this run
        met the usage limit and parked it. `worktree` is a copy the agent may read and,
        with the tools for it, change. `job` names the route when it is not the stage's
        own. `extra` goes to the run as it is: image, limits, environment, data mounts."""
        job = job or stage
        route = self.config.routes[job]
        ready, before = self.agent_ready(route.harness)
        if not ready:
            return None
        model = route.model(attempt)
        run_id = self.store.start_run(target, slug, component, stage, attempt, route.harness,
                                      model)
        suffix = "jsonl" if route.harness == "claude" else "log"
        log = self.state_root / "runs" / f"{run_id:05d}-{stage}-{slug}.{suffix}"
        log.parent.mkdir(parents=True, exist_ok=True)
        self._log(f"{time.strftime('%H:%M:%S')} {target}/{slug}: {stage} with {model}")
        asked = dict(job=job, model=model, prompt=prompt, schema=schema, outcomes=outcomes,
                     log=log, **extra)
        if route.harness == "claude":
            result = self.agents.claude_task(worktree=worktree, **asked,
                                             **({"tools": tools} if tools else {}))
        else:
            empty = None if worktree else Path(tempfile.mkdtemp(prefix="factory-empty-"))
            try:
                result = self.agents.agy_task(worktree=worktree or empty, **asked)
            finally:
                if empty:
                    self.discard(empty)
        return result if self.settle(run_id, route.harness, before, result) else None

    def _cached_agy_quota(self, *, fresh: bool = False) -> dict | None:
        fn = self.agents.agy_quota
        with self._agy_quota_lock:
            cached = self._agy_quota_cache
            now = time.monotonic()
            if not fresh and cached is not None and cached[2] is fn \
                    and (now - cached[0]) < AGY_QUOTA_CACHE_SECONDS:
                return cached[1]
        quota = fn()
        with self._agy_quota_lock:
            self._agy_quota_cache = (time.monotonic(), quota, fn)
        return quota

    def agy_ready(self) -> tuple[bool, dict | None]:
        """Whether a Gemini run may start, and the usage windows as they stand. Parks
        Google's queue when a window is nearly used up."""
        if self.store.parked("agy"):
            return False, None
        before = self._cached_agy_quota()
        low = [(name, window) for name, window in (before or {}).items()
               if window.get("remaining") is not None and window["remaining"] < LOW_QUOTA]
        if low:
            with self._agy_quota_lock:
                self._agy_quota_cache = None
            name, window = low[0]
            until = window.get("resets_at") or time.time() + DEFAULT_PARK_SECONDS
            self.store.park("agy", until, f"Google's {name} window is used up")
            self._log("Google's usage window is used up; Gemini runs are parked")
            return False, before
        return True, before

    # -- the loop --------------------------------------------------------------------
    def refresh_target(self, target: RepoConfig, *, force: bool = False) -> None:
        """Fetch one repository unless it was fetched within `fetch_interval`."""
        workshop = self.sides(target)[0]
        with self._fetch_lock:
            lock = self._repo_locks.setdefault(target.repo, threading.Lock())
        with lock:
            now = time.monotonic()
            last = self._last_fetch.get(target.repo)
            if not force and not workshop.is_local and last is not None \
                    and (now - last) < self.fetch_interval:
                return
            workshop.fetch()
            self._last_fetch[target.repo] = time.monotonic()

    def refresh(self, *, force: bool = False) -> None:
        """Fetch every repository that has work in progress, once."""
        names = {request.target for request in self.store.requests(st.R_ACTIVE)}
        names |= {target for target, _slug in self.store.features()}
        names &= set(self.config.targets)  # a retired target's records stay
        fetched: set[str] = set()
        for name in sorted(names):
            target = self.config.target(name)
            if target.repo not in fetched:
                self.refresh_target(target, force=force)
                fetched.add(target.repo)

    def step(self) -> bool:
        """Do one thing for the first piece of work that can move, here and now. False
        when nothing can: everything is finished, parked, or waiting for the owner."""
        self.flush()
        moved = self.discover() or self._first_that_moves()
        self.flush()
        return moved

    def _first_that_moves(self) -> bool:
        self.refresh()
        tried: dict[str, float] = {}
        while tasks := self._tasks(set(), tried, until_idle=True):
            for work_key, _locks, action in tasks:
                if action():
                    return True
                tried[work_key] = time.monotonic()
        return False

    def _request_step(self, request: st.RequestState):
        """The step a request is due. While it is built, its components have their own and
        the request listens to the owner."""
        if request.kind == "explore":  # one step and no gates
            return self.explore_step
        if request.kind == "staged" and request.state == st.R_BUILDING:
            return self.stages_step
        return {st.R_NEW: self.plan_step, st.R_QUESTIONS: self.answer_step,
                st.R_DRAFTING: self.draft_step, st.R_BRIEF: self.brief_step,
                st.R_BUILDING: self.listen_step,
                st.R_SYNC: self.sync_step, st.R_ACCEPTANCE: self.acceptance_step
                }.get(request.state)

    def _request_task(self, request: st.RequestState) -> bool:
        def _act() -> bool:
            cur = self.store.request(request.target, request.issue)
            if cur is None or cur.state not in st.R_ACTIVE:
                return False
            step = self._request_step(cur)
            return step(cur) if step is not None else False

        return self.guarded(f"{request.target}/{request.slug}", _act,
                            (request.target, request.issue))

    def _component_task(self, target_name: str, slug: str, component_name: str,
                        expected_state: str, issue: tuple[str, int] | None) -> bool:
        def _act() -> bool:
            target = self.config.target(target_name)
            feature = self.load_feature(target, slug)
            if feature is None:
                return False
            state = self.store.component(target.name, slug, component_name)
            if state.state != expected_state:
                return True
            if expected_state == st.DECISION:
                decision = self.store.active_decision(target.name, slug, component_name)
                return decision is not None and self.decision_step(feature, state, decision)
            handler = {st.READY: self.build, st.GATE: self.gate_step,
                       st.REVIEW: self.review_step}.get(state.state)
            return handler(feature, state) if handler is not None else False

        return self.guarded(f"{target_name}/{slug}/{component_name}", _act, issue)

    def _land_task(self, request: st.RequestState, target_name: str, slug: str) -> bool:
        def _act() -> bool:
            cur_req = self.store.request(request.target, request.issue)
            if cur_req is None or cur_req.state != st.R_BUILDING:
                return False
            feature = self.load_feature(self.config.target(target_name), slug)
            if feature is None:
                return False
            return self.land(cur_req, feature)

        return self.guarded(f"{target_name}/{slug}", _act, (request.target, request.issue))

    def _announce_task(self, request: st.RequestState) -> bool:
        def _act() -> bool:
            cur = self.store.request(request.target, request.issue)
            return cur is not None and self.announce_step(cur)

        return self.guarded(f"{request.target}/{request.slug}/{ANNOUNCEMENT}", _act)

    def _attempt(self, work_key: str, action) -> tuple[bool, bool]:
        """Do one piece of work in this thread: whether it moved, and whether it ran the
        gate. A step that only looked at GitHub is cheap to repeat; a gate run is not."""
        self._progress.gated = False
        return self.live.during(work_key, action), self._progress.gated

    def _tasks(self, active_locks: set[str], waiting: dict[str, float],
               until_idle: bool) -> list[tuple[str, set[str], object]]:
        """Everything that could be done now, as (key, locks, action), in the order to
        start it. Two pieces of work that share a lock never run at the same time.
        `waiting` holds what was tried and did not move, and when to try it again."""
        tasks: list[tuple[str, set[str], object]] = []

        def eligible(work_key: str, locks: set[str]) -> bool:
            if locks & active_locks:
                return False
            again = waiting.get(work_key)
            return again is None or (not until_idle and time.monotonic() >= again)

        for req in self.store.requests(st.R_ACTIVE):
            if req.target not in self.config.targets or self._request_step(req) is None:
                continue
            work_key = f"req:{req.target}/{req.slug}"
            locks = {work_key}
            if req.kind != "explore" and req.state in (st.R_BRIEF, st.R_SYNC, st.R_ACCEPTANCE):
                locks.add(f"fgate:{req.target}/{req.slug}")
            change = self.change_of(req.target, req.slug)
            if change is not None and change.state == st.D_OPEN and any(
                    k.startswith(f"comp:{req.target}/{req.slug}/") for k in active_locks):
                continue  # taking it changes the components, so none may be in hand
            if eligible(work_key, locks):
                tasks.append((work_key, locks, lambda r=req: self._request_task(r)))

        for target_name, slug in self.store.features():
            if target_name not in self.config.targets:
                continue
            req = self.store.request_for(target_name, slug)
            if req is not None and req.state != st.R_BUILDING:
                continue  # landed, stopped, or past building
            if f"req:{target_name}/{slug}" in active_locks:
                continue
            target = self.config.target(target_name)
            feature = self.load_feature(target, slug)
            if feature is None:
                continue
            held = self.change_of(target_name, slug) is not None  # the brief may change
            merged: set[str] = set()
            states: dict[str, st.ComponentState] = {}
            for component in feature.plan.components:
                state = self.store.component(target.name, slug, component.name)
                comp_key = f"comp:{target.name}/{slug}/{component.name}"
                if state.state != st.MERGED and comp_key not in active_locks \
                        and self.promoted(feature, component.name):
                    # Merged while the daemon was not looking, or just before it stopped.
                    self.sides(target)[0].delete(target.work_branch(slug, component.name))
                    state.state, state.note = st.MERGED, "merged on GitHub"
                    self.store.save(state)
                states[component.name] = state
                if state.state == st.MERGED:
                    merged.add(component.name)
            if held:
                continue
            issue = (target_name, req.issue) if req else None
            for component in feature.plan.components:
                state = states[component.name]
                if state.state == st.MERGED:
                    continue
                comp_key = f"comp:{target.name}/{slug}/{component.name}"
                if state.state == st.DECISION:
                    decision = self.store.active_decision(target.name, slug, component.name)
                    if decision is None:
                        continue
                    locks = {comp_key, f"fgate:{target.name}/{slug}"} \
                        if decision.state == st.D_OPEN else {comp_key}
                    if eligible(comp_key, locks):
                        tasks.append((
                            comp_key, locks,
                            lambda t=target.name, s=slug, c=component.name, i=issue:
                                self._component_task(t, s, c, st.DECISION, i),
                        ))
                    continue
                if not set(component.depends_on) <= merged:
                    continue
                locks = {comp_key, f"fgate:{target.name}/{slug}"} \
                    if state.state == st.GATE else {comp_key}
                if eligible(comp_key, locks):
                    tasks.append((
                        comp_key, locks,
                        lambda t=target.name, s=slug, c=component.name, es=state.state, i=issue:
                            self._component_task(t, s, c, es, i),
                    ))
            if req is not None and len(merged) == len(feature.plan.components):
                has_comp = any(k.startswith(f"comp:{target.name}/{slug}/") for k in active_locks)
                land_key = f"land:{target.name}/{slug}"
                locks = {land_key, f"fgate:{target.name}/{slug}", f"req:{target.name}/{slug}"}
                if not has_comp and eligible(land_key, locks):
                    tasks.append((land_key, locks,
                                  lambda r=req, t=target_name, s=slug: self._land_task(r, t, s)))

        # Last, because nothing waits for one, and beside the request, which still hears the owner.
        for req in self.store.requests((st.R_BRIEF, st.R_ACCEPTANCE)):
            work_key = f"announce:{req.target}/{req.slug}/{ANNOUNCEMENT}"
            if req.target in self.config.targets and eligible(work_key, {work_key}) \
                    and self.announcement_due(req) is not None:
                tasks.append((work_key, {work_key}, lambda r=req: self._announce_task(r)))

        if not tasks:
            upkeep_steps = (
                ("owner_changes", "owner changes", self.owner_changes),
                ("weekly_step", "the weekly report", self.weekly_step),
                ("nightly_step", "the nightly stage", self.nightly_step),
            )
            for name, guard_key, fn in upkeep_steps:
                work_key = f"upkeep:{name}"
                locks = {work_key}
                if eligible(work_key, locks):
                    tasks.append((work_key, locks,
                                  lambda gk=guard_key, f=fn: self.guarded(gk, f)))
        return tasks

    def run(self, until_idle: bool = False, interval: int = 60, max_steps: int | None = None
            ) -> None:
        """Keep up to `concurrency` pieces of work going, starting the next as each ends.
        Work that is waiting is looked at every `poll_seconds`, or every `interval` seconds
        if the look ran the gate."""
        self.live.begin()
        self.recover()
        steps = failures = 0
        last = None
        in_flight: dict[Future, tuple[str, set[str]]] = {}
        active_locks: set[str] = set()
        waiting: dict[str, float] = {}
        poll = min(self.poll_seconds, interval)
        with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
            while (max_steps is None or steps < max_steps) or in_flight:
                self.live.beat()
                try:
                    self.flush()
                    if (max_steps is None or steps + len(in_flight) < max_steps) \
                            and self.discover():
                        waiting.clear()
                        steps += 1
                        self.flush()
                        failures, last = 0, None
                        continue
                    if max_steps is None or steps + len(in_flight) < max_steps:
                        self.refresh()
                        for work_key, locks, fn in self._tasks(
                                active_locks, waiting, until_idle):
                            if len(in_flight) >= self.concurrency:
                                break
                            if max_steps is not None and steps + len(in_flight) >= max_steps:
                                break
                            if locks & active_locks:
                                continue
                            active_locks |= locks
                            started = pool.submit(self._attempt, work_key, fn)
                            in_flight[started] = (work_key, locks)
                except Exception as err:
                    if self.strict or until_idle:
                        raise
                    # GitHub or the network is away, or something outside any one piece
                    # of work failed. Nothing is lost: wait, longer each time, and go on.
                    failures += 1
                    detail = f"{type(err).__name__}: {err}"[:600]
                    if detail != last:
                        self.store.incident("unreachable" if transient(err) else "error", detail)
                        self._log(f"{time.strftime('%H:%M:%S')} {detail}; waiting")
                    last = detail
                    self.live.rest(min(interval * failures, 900))
                    continue

                if in_flight:
                    done, _ = wait(
                        in_flight,
                        timeout=None if until_idle else min(interval, 5),
                        return_when=FIRST_COMPLETED,
                    )
                    if not done:
                        failures, last = 0, None
                        continue
                    for fut in done:
                        work_key, locks = in_flight.pop(fut)
                        active_locks -= locks
                        try:
                            moved, gated = fut.result()
                        except Exception as err:
                            if self.strict or until_idle:
                                raise
                            failures += 1
                            detail = f"{type(err).__name__}: {err}"[:600]
                            if detail != last:
                                self.store.incident(
                                    "unreachable" if transient(err) else "error", detail)
                                self._log(f"{time.strftime('%H:%M:%S')} {detail}; waiting")
                            last = detail
                            waiting[work_key] = time.monotonic() + interval
                            self.live.rest(min(interval * failures, 900))
                        else:
                            failures, last = 0, None
                            if moved:
                                waiting.clear()
                                steps += 1
                            else:
                                waiting[work_key] = time.monotonic() \
                                    + (interval if gated else poll)
                    self.flush()
                    continue

                if until_idle:
                    return
                if max_steps is not None and steps >= max_steps:
                    return
                self.store.set_mark("daemon:alive", str(int(time.time())))
                self.live.rest(poll)

def make_daemon(config: Config, log=print, session: str = SESSION) -> Daemon:
    """The daemon with its real sides: GitHub through the agent App, agents in containers.

    A command that works beside the running daemon for minutes (`factory init`) passes
    its own `session`: its containers, scratch directory and clone are then not the
    ones a daemon start clears or the daemon fetches into."""
    from factory.agents import Agents
    from factory.credentials import load_secrets
    from factory.github import App, state_dir
    from factory.sandbox import Sandbox, cache_dir

    # Scratch directories go where a later start can find and clear them, and the
    # containers the daemon and its gate start carry its label for the same reason.
    scratch = cache_dir() / "tmp" / session
    scratch.mkdir(parents=True, exist_ok=True)
    os.environ["TMPDIR"] = str(scratch)
    os.environ["FACTORY_SESSION"] = session
    tempfile.tempdir = None

    app = App("agent")
    identity = bot_identity(app.record["slug"])
    state = state_dir()
    secrets = load_secrets()
    scanner = Scanner(secrets)
    sandbox = Sandbox()
    return Daemon(
        config, st.Store(state / "factory.db"),
        Agents(sandbox, secrets.get("CLAUDE_CODE_OAUTH_TOKEN"), scanner.learn),
        scanner=scanner, state_root=state, log=log,
        housekeeping=lambda: sandbox.clear_session(session, scratch) + sandbox.reset_proxies(),
        hubs=lambda target: Hub(target, Client(target.repo, app.token)),
        workshops=lambda target: Workshop(
            target, state / session / f"{target.repo.replace('/', '--')}.git", app.token,
            identity=identity),
        concurrency=config.concurrency, fetch_interval=15.0,
        live=Live(state / "live") if session == SESSION else None)
