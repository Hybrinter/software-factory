"""Stand-ins for the daemon's tests: GitHub as a few dictionaries, scripted agents, and
the gate's real rules run in-process on the fixture repository."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from pathlib import Path

from conftest import A1_CHECK, CUBE, Fixture
from factory import evidence
from factory import store as st
from factory.agents import AgentResult
from factory.config import DEFAULT_ROUTES, Config, RepoConfig
from factory.credentials import Scanner
from factory.daemon import Daemon
from factory.gate import (
    State,
    checks_holds,
    evaluate_brief,
    evaluate_component,
    evaluate_decision,
    evaluate_sync,
    evaluate_trunk,
    merge_records,
    read_contract,
    read_plan,
)
from factory.service import REVIEW_PASS, Kind, classify
from factory.sides import Workshop
from local import UnsafeLocalRunner

TARGET = RepoConfig("fix", "o/r", "trunk", "feat/", "work/", ("owner",))
TOKEN = "sk-ant-oat01-" + "Zq9" * 30  # shaped like a credential; not one


class FakeHub:
    def __init__(self) -> None:
        self.pulls: dict[int, tuple[str, str]] = {}
        self.titles: dict[int, str] = {}
        self.bodies: dict[int, str] = {}
        self.merged: set[int] = set()
        self.closed: set[int] = set()
        self.heads: dict[int, str] = {}  # set by the stand-in gate
        self.reviews: list[tuple[int, str, str]] = []
        self.comments: list[tuple[int, str]] = []
        self.labels: list[tuple[int, str]] = []
        self.issues: dict[int, dict] = {}
        self.undrafted: dict[int, str] = {}  # who took the draft label off each issue
        self.approvals: dict[int, str] = {}  # the commit the owner approved on each pull
        self.approved_at: dict[int, str] = {}  # when; if not here, just now
        self.words: list[tuple[int, str, str]] = []  # what the owner wrote: number, time, text
        self.clock = 0
        self.pinned: int | None = None
        self.pages: dict[int, tuple[str, str, str]] = {}  # on each pull: name, HTML, commit
        self.tips = lambda branch: ""  # the commit of a branch on the stand-in remote

    def tick(self) -> str:
        self.clock += 1
        return f"2026-01-01T00:{self.clock // 60:02d}:{self.clock % 60:02d}Z"

    # -- what the daemon calls ------------------------------------------------------
    def ensure_pr(self, head, base, title, body):
        for number, pair in self.pulls.items():
            if pair == (head, base) and number not in self.merged | self.closed:
                return number
        number = 100 + len(self.pulls)
        self.pulls[number] = (head, base)
        self.titles[number], self.bodies[number] = title, body
        return number

    def update_pr(self, number, body, title=None):
        self.bodies[number] = body
        if title:
            self.titles[number] = title

    def publish_page(self, number, name, html, sha):
        self.pages[number] = (name, html, sha)

    def pull(self, number):
        gone = number in self.merged or number in self.closed
        return {"state": "closed" if gone else "open", "merged": number in self.merged,
                "head": self.heads.get(number, ""), "body": self.bodies.get(number, "")}

    def approved(self, number, sha, owners):
        return self.approved_at.get(number, "9999") if self.approvals.get(number) == sha else None

    def owner_words(self, number, since, owners):
        return sorted((at, body) for n, at, body in self.words if n == number
                      and at > (since or ""))

    def post_review(self, number, sha, body):
        self.reviews.append((number, sha, body))

    def review_on(self, number, sha):
        found = None
        for pr, commit, body in self.reviews:
            if pr == number and commit == sha:
                found = body
        return found

    def open_pulls(self):
        gone = self.merged | self.closed
        return [{"number": number, "base": base, "head": head, "same_repo": True,
                 "sha": self.heads.get(number) or self.tips(head)}
                for number, (head, base) in self.pulls.items() if number not in gone]

    def find_comment(self, number, marker):
        return next(("posted" for n, body in self.comments if n == number and marker in body),
                    None)

    def find_issue(self, marker, label):
        return next((number for number, issue in self.issues.items()
                     if marker in issue["body"] and label in issue["labels"]), None)

    def pin(self, number):
        self.pinned = number
        return True

    def comment(self, number, body):
        self.comments.append((number, body))
        return self.tick()

    def label(self, number, label):
        if (number, label) not in self.labels:  # as on GitHub, where labels are a set
            self.labels.append((number, label))

    def unlabel(self, number, label):
        self.labels = [pair for pair in self.labels if pair != (number, label)]

    def open_requests(self):
        return [issue for issue in self.issues.values() if issue["state"] == "open"
                and "factory-request" in issue["labels"]]

    def undrafted_by(self, number):
        return self.undrafted.get(number)

    def issue(self, number):
        return self.issues.get(number)

    def issue_text(self, number):
        issue = self.issues.get(number)
        return f"{issue['title']}\n\n{issue['body']}".strip() if issue else None

    def open_issue(self, title, body, labels):
        number = 900 + len(self.issues)
        self.issues[number] = {"number": number, "title": title, "body": body, "state": "open",
                               "labels": list(labels), "user": {"login": "factory-agent[bot]"}}
        return number

    def close_issue(self, number):
        if number in self.pulls:  # GitHub closes both with the same call
            self.closed.add(number)
        else:
            self.issues[number]["state"] = "closed"

    # -- what a test does as the owner, or reads ------------------------------------
    def file(self, number, title, body, author="owner", labels=("factory-request",)):
        self.issues[number] = {"number": number, "title": title, "body": body, "state": "open",
                               "labels": list(labels), "user": {"login": author}}

    def undraft(self, number, login="owner"):
        self.issues[number]["labels"].remove("draft")
        self.undrafted[number] = login

    def say(self, number, body):
        self.words.append((number, self.tick(), body))

    def review_for(self, number, sha):
        found = None
        for pr, commit, body in self.reviews:
            if pr == number and commit == sha:
                found = (REVIEW_PASS in body, body)
        return found

    def said(self, number) -> str:
        """Everything the factory posted on an issue or pull request."""
        return "\n\n".join(body for n, body in self.comments if n == number)


ANNOUNCED = "<!doctype html><title>Cube</title><h1>Cube any number</h1>"


class FakeAgents:
    """Scripted agents. Each run pops the next script for its job."""

    def __init__(self) -> None:
        self.builds: list = []
        self.reviews: list = []
        self.tasks: dict[str, list] = {}
        self.build_calls: list[dict] = []
        self.review_calls: list[dict] = []
        self.task_calls: list[dict] = []
        self.claude_used = 0.20

    def build(self, **kw):
        self.build_calls.append(kw)
        script = self.builds.pop(0)
        result = script(kw["worktree"]) if callable(script) else script
        if result is None:
            result = AgentResult(kw["harness"], kw["model"], ok=True, outcome="done",
                                 summary="Built it.", text="Built it.")
        result.harness, result.model = kw["harness"], kw["model"]
        if kw["harness"] == "claude":
            result.quota_before = {"seven_day": {"used": self.claude_used}}
            self.claude_used += 0.01
        return result

    def claude_quota(self):
        return {"seven_day": {"used": self.claude_used}}

    def review(self, **kw):
        self.review_calls.append(kw)
        findings = self.reviews.pop(0) if self.reviews else []
        if isinstance(findings, AgentResult):
            return findings
        return AgentResult(kw["harness"], kw["model"], ok=True,
                           outcome="block" if findings else "pass",
                           detail={"findings": findings, "summary": "Read the change."},
                           summary="Read the change.", text="Read the change.")

    def agy_quota(self):
        return {"weekly": {"remaining": 0.9, "resets_at": time.time() + 1000},
                "five_hour": {"remaining": 0.9, "resets_at": time.time() + 1000}}

    def calls(self, job: str) -> list[dict]:
        return [call for call in self.task_calls if call["job"].split(".")[0] == job]

    def claude_task(self, **kw):
        result = self._task("claude", kw)
        self.claude_used += 0.01 if result.ok else 0
        return result

    def agy_task(self, **kw):
        return self._task("agy", kw)

    def _task(self, harness: str, kw: dict) -> AgentResult:
        self.task_calls.append({**kw, "harness": harness})
        job = kw["job"].split(".")[0]
        queue = self.tasks.get(kw["job"], self.tasks.get(job)) or []
        if queue:
            script = queue.pop(0)
            # An acceptance author's script writes files; the others see the whole call.
            seen = kw["worktree"] if job == "acceptance" else kw
            detail = script(seen) if callable(script) else script
            if detail is None:
                detail = {"outcome": "written", "summary": "Wrote the checks."}
        elif job == "council":  # by default, a second planner who is content with the plan
            detail = {"base": "A", "why": "It is fine.", "points": [], "questions": []} \
                if "base" in kw["schema"]["properties"] else {"outcome": "plan"} \
                if "decline" in kw["schema"]["properties"]["outcome"]["enum"] \
                else {"outcome": "sign"}
        elif job == "translate":  # by default, a reader who says something for each
            detail = {"rows": [{"row": row, "asserts": f"what {row}'s code asserts"}
                               for row in re.findall(r"^### (\w+): ", kw["prompt"], re.M)]}
        elif job == "compare":  # by default, every check says what its row says
            detail = {"rows": [{"row": row, "same": True, "difference": ""}
                               for row in re.findall(r"^### (\w+)$", kw["prompt"], re.M)]}
        elif job == "announce":
            (kw["worktree"] / "announcement.html").write_text(ANNOUNCED)
            detail = {"outcome": "written", "summary": "Wrote the page."}
        else:
            return AgentResult(harness, kw["model"], failure="no_result",
                               summary="nothing was scripted for this run")
        if isinstance(detail, AgentResult):
            return detail
        return AgentResult(harness, kw["model"], ok=True,
                           outcome=detail.get("outcome"), detail=detail,
                           summary=str(detail.get("summary", "")), text=json.dumps(detail))


def write(files: dict[str, str]):
    """A script for an agent run: write these files into its working directory."""
    def script(worktree: Path):
        for name, content in files.items():
            target = worktree / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
    return script


class World:
    """A daemon with stand-in sides. With `feature`, the fixture's hand-made brief for
    `cube` is already merged and queued, as in phase 2; without, there is only a trunk."""

    def __init__(self, fx: Fixture, tmp: Path, feature: bool = True) -> None:
        self.fx = fx
        self.hub, self.agents = FakeHub(), FakeAgents()
        self.store = st.Store(":memory:")
        if feature:
            fx._git("branch", "feat/cube", fx.feature)
            self.store.add_feature("fix", "cube")
        # Nothing is checked out by name, so the daemon may push to any branch.
        fx._git("checkout", "-q", "--detach", "trunk")
        self.gate_calls = 0
        self.records: list[dict] = []
        self.tmp = tmp
        self.nightly_results: list[dict] = []
        self.hub.tips = lambda branch: fx.repo.commit(f"refs/heads/{branch}")
        self.daemon = self.start()

    def start(self) -> Daemon:
        """A daemon on this world's store, GitHub and remote: the first one, or the one
        that starts after the last was stopped."""
        daemon = Daemon(
            Config({"fix": TARGET}, dict(DEFAULT_ROUTES), nightly_hour=24), self.store,
            self.agents,
            scanner=Scanner({"CLAUDE_CODE_OAUTH_TOKEN": TOKEN}), state_root=self.tmp / "state",
            hubs=lambda target: self.hub,
            workshops=lambda target: Workshop(target, self.tmp / "mirror.git",
                                              remote=str(self.fx.path)),
            gate=self.gate, images=lambda repo, contract, trusted: "image",
            runners=lambda repo, contract, trusted, data_root=None: UnsafeLocalRunner(
                repo, contract.environment.seed_env, contract, data_root),
            nightly=lambda target, slugs: self.nightly_results.pop(0),
            log=lambda _: None, concurrency=4)
        daemon.poll_seconds = 0
        daemon.strict = True
        daemon.now = self.hub.tick
        return daemon

    def gate(self, target, number) -> dict:
        """The gate's real rules, on the stand-in remote. Green merges by moving the base
        branch, as GitHub would."""
        self.gate_calls += 1
        repo = self.fx.repo
        head_ref, base_ref = self.hub.pulls[number]
        if number in self.hub.merged | self.hub.closed:
            return {"kind": "not ours", "state": None, "why": "closed"}
        head, base = repo.commit(f"refs/heads/{head_ref}"), repo.commit(f"refs/heads/{base_ref}")
        trunk = repo.commit("refs/heads/trunk")
        self.hub.heads[number] = head
        what = classify(TARGET, base_ref, head_ref, True)
        approved = self.hub.approvals.get(number) == head
        factory = self.fx.runner_factory()
        if what.kind is Kind.COMPONENT:
            verdict = evaluate_component(
                repo, base, head, what.slug, what.component, factory, approved=approved,
                review_lookup=lambda: self.hub.review_for(number, head))
        elif what.kind is Kind.BRIEF:
            verdict = evaluate_brief(repo, base, head, what.slug, approved, trunk)
        elif what.kind is Kind.DECISION:
            verdict = evaluate_decision(repo, base, head, what.slug, factory, approved)
        elif what.kind is Kind.SYNC:
            verdict = evaluate_sync(repo, base, head, trunk, factory)
        elif what.kind is Kind.OWNER:
            verdict = evaluate_trunk(repo, base, head, factory, approved)
        else:
            assert what.kind is Kind.ACCEPTANCE, what
            verdict = evaluate_trunk(repo, base, head, factory, approved, slug=what.slug,
                                     records=[r for r in self.records if r["slug"] == what.slug])
            if verdict.state is not State.PENDING:
                self.report(number, what.slug, base, head, verdict)
        merged = None
        alone = False
        if what.kind is Kind.ACCEPTANCE and verdict.state is State.GREEN:
            contract = read_contract(repo, base)
            alone = contract.landing == "checks" and not checks_holds(
                read_plan(repo, head, what.slug, contract), contract,
                [entry.path for entry in repo.diff(base, head)], verdict.rows, self.records)
        if verdict.state is State.GREEN and (
                what.kind is not Kind.ACCEPTANCE or approved or alone):
            self.fx._git("update-ref", f"refs/heads/{base_ref}", head)
            self.hub.merged.add(number)
            merged = True
        self.records.append({
            "pr": number, "kind": what.kind.value, "slug": what.slug,
            "component": what.component, "state": verdict.state.value, "merged": merged,
            "approved": approved, "report": verdict.report,
            "rows": [{"row": r.row, "check": r.check, "before": r.before,
                      "tree_before": r.tree_before, "sha256": r.sha256} for r in verdict.rows]})
        return {"kind": what.kind.value, "state": verdict.state.value, "slug": what.slug,
                "component": what.component, "waiting": verdict.waiting, "merged": merged,
                "reasons": verdict.reasons, "review_reasons": verdict.review_reasons,
                "checks": [{"id": o.check_id, "passed": o.passed, "tail": o.tail}
                           for o in verdict.outcomes]}

    def report(self, number, slug, base, head, verdict) -> None:
        """The evidence report, written into the acceptance pull request as the gate does."""
        repo = self.fx.repo
        contract = read_contract(repo, head)
        plan = read_plan(repo, head, slug, contract)
        merged = merge_records(self.records, slug)
        samples = [evidence.Sample(component, pr, self.hub.bodies.get(pr, "").split("\n\n")[0])
                   for component, pr in evidence.pick_samples(head, merged)]
        body = evidence.report(
            repo, base, head, plan, contract, state=verdict.state.value, reasons=verdict.reasons,
            outcomes=verdict.outcomes, rows=verdict.rows, seed=verdict.seed, merged=merged,
            samples=samples, rebuilt=verdict.report)
        self.hub.bodies[number] = evidence.carry_ticks(self.hub.bodies.get(number, ""), body)

    # -- what a test does or reads ---------------------------------------------------
    def state(self, component: str = "cube", slug: str = "cube") -> st.ComponentState:
        return self.store.component("fix", slug, component)

    def run(self, max_steps: int = 60) -> None:
        self.daemon.run(until_idle=True, max_steps=max_steps)

    def approve(self, number: int) -> None:
        """The owner approves a pull request as it stands now."""
        self.hub.approved_at[number] = self.hub.tick()
        self.hub.approvals[number] = self.fx.repo.commit(f"refs/heads/{self.hub.pulls[number][0]}")

    def commit(self, branch: str, files: dict, message: str = "change") -> str:
        """Commit on a branch of the stand-in remote, as someone other than the daemon."""
        sha = self.fx.commit(branch, branch, files, message)
        self.fx._git("checkout", "-q", "--detach")
        return sha

    def remote_has(self, branch: str) -> bool:
        return self.fx.repo.run("rev-parse", "--verify", "-q", f"refs/heads/{branch}",
                                check=False).returncode == 0

    def read(self, branch: str, path: str) -> str | None:
        raw = self.fx.repo.read(branch, path)
        return raw.decode() if raw is not None else None


def two_at_once(fx: Fixture, tmp: Path, building) -> World:
    """A world with one feature of two components that do not depend on each other, and
    whose GitHub and gate can be used from several threads. `building(component)` is
    called inside each build."""
    dbl = '. src/calc/dbl.sh\n[ "$(dbl 4)" = 8 ]\n'
    digest = {name: hashlib.sha256(text.encode()).hexdigest()
              for name, text in (("a1", A1_CHECK), ("a2", dbl))}
    plan = f"""\
version: 1
slug: par
kind: feature
components:
  - {{name: cube, paths: ["src/calc/cube.sh"], rows: [A1]}}
  - {{name: dbl, paths: ["src/calc/dbl.sh"], rows: [A2]}}
acceptance:
  - {{row: A1, staged: specs/par/acceptance/test_a1.sh.staged, sha256: {digest['a1']},
     final: tests/acceptance/test_a1.sh, component: cube, check: tests}}
  - {{row: A2, staged: specs/par/acceptance/test_a2.sh.staged, sha256: {digest['a2']},
     final: tests/acceptance/test_a2.sh, component: dbl, check: tests}}
"""
    fx.commit("feat/par", "trunk", {
        "specs/par/brief.md": "# Parallel\n", "specs/par/plan.yaml": plan,
        "specs/par/acceptance/test_a1.sh.staged": A1_CHECK,
        "specs/par/acceptance/test_a2.sh.staged": dbl}, "brief")
    fx._git("checkout", "-q", "--detach")

    world = World(fx, tmp, feature=False)
    lock = threading.RLock()

    def one_at_a_time(call):
        def wrapped(*args, **kw):
            with lock:
                return call(*args, **kw)
        return wrapped

    for name in ("tick", "ensure_pr", "pull", "post_review", "review_on", "comment",
                 "approved", "open_pulls", "review_for", "update_pr", "issue_text"):
        setattr(world.hub, name, one_at_a_time(getattr(world.hub, name)))
    world.gate = one_at_a_time(world.gate)

    def build(**kw):
        component = "cube" if "src/calc/cube.sh" in kw["prompt"] else "dbl"
        building(component)
        write({"src/calc/cube.sh": CUBE} if component == "cube" else
              {"src/calc/dbl.sh": "dbl() { echo $(( $1 * 2 )); }\n"})(kw["worktree"])
        return AgentResult(
            "claude", kw["model"], ok=True, outcome="done", summary="Built.", text="Built.",
            quota_before={"seven_day": {"used": 0.2}}, quota_after={"seven_day": {"used": 0.2}})

    world.agents.build = build
    world.store.add_feature("fix", "par")
    world.daemon = world.start()
    return world
