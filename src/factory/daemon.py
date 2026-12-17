"""`factoryd`: the loop that turns a request into work landed on the trunk (design
sections 2.1 and 2.6).

Deterministic code, not an agent. It takes each request through planning to the brief
the owner approves (`pipeline.py`), builds the approved plan's components, raises
decisions when only the owner can move one on (`decisions.py`), and brings the finished
feature to the owner for acceptance (`landing.py`). This module holds the loop and the
building: each component, in dependency order, moves through the same steps:

    ready   -> a builder run in a container; the daemon commits and pushes the result
    gate    -> the gate judges the pull request and merges it if it is green
    review  -> the reviewer reads the change, once the checks have passed
    merged, or decision when only the owner can move it on

Agents hold no GitHub credential. The daemon pushes their commits and posts their
text through the agent App, and searches both for credentials first. It does not
hold the gate's key: it runs the gate as a separate command.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from factory import store as st
from factory.config import Config, RepoConfig
from factory.contract import Contract, ContractError
from factory.credentials import Scanner
from factory.decisions import DecisionSteps
from factory.gate import read_contract, read_plan
from factory.git import GitError, Repo
from factory.github import Client, call
from factory.globs import matches_any
from factory.intake import REQUEST_LABEL
from factory.landing import LandingSteps
from factory.pipeline import CheckSteps, RequestSteps
from factory.plan import Plan, PlanError
from factory.prompts import GROUNDS, builder_prompt, reviewer_prompt
from factory.runner import PodmanRunner
from factory.service import REVIEW_BLOCK, REVIEW_PASS

RUN_MARKER = "<!-- factory:run target={target} slug={slug} component={component} -->"
INLINE_DIFF_BYTES = 60_000
LOW_QUOTA = 0.02  # park a vendor when less than this share of a window is left
DEFAULT_PARK_SECONDS = 3600
MAX_REVIEW_FAILURES = 3


@dataclass
class Feature:
    target: RepoConfig
    slug: str
    tip: str  # the feature branch's commit: everything on it passed the gate
    contract: Contract
    plan: Plan
    brief: str

    @property
    def branch(self) -> str:
        return self.target.feature_branch(self.slug)


class Workshop:
    """The daemon's own clone of a repository, and its pushes as the agent App."""

    def __init__(self, target: RepoConfig, path: Path, token_source=None,
                 remote: str | None = None, identity: tuple[str, str] | None = None) -> None:
        self.target, self.path, self.token_source = target, path, token_source
        self.remote = remote or f"https://github.com/{target.repo}.git"
        self.identity = identity or ("factory-agent", "factory-agent@users.noreply.github.com")
        self.repo = Repo(path)

    def _auth(self) -> dict[str, str]:
        if self.token_source is None:
            return {}
        # The token goes in through the environment, never the command line.
        basic = base64.b64encode(f"x-access-token:{self.token_source()}".encode()).decode()
        return {"GIT_CONFIG_COUNT": "2",
                "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
                "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
                "GIT_CONFIG_KEY_1": "credential.helper", "GIT_CONFIG_VALUE_1": ""}

    def fetch(self) -> None:
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "init", "-q", "--bare", str(self.path)], check=True)
        self.repo.run("fetch", "-q", "--prune", "--no-tags", self.remote,
                      "+refs/heads/*:refs/heads/*", env=self._auth())

    def tip(self, branch: str) -> str | None:
        done = self.repo.run("rev-parse", "--verify", "-q", f"refs/heads/{branch}^{{commit}}",
                             check=False)
        return done.stdout.decode().strip() or None

    def has(self, sha: str) -> bool:
        return self.repo.run("cat-file", "-e", f"{sha}^{{commit}}", check=False).returncode == 0

    def push(self, sha: str, branch: str, force: bool = True) -> None:
        self.repo.run("push", "-q", *(["--force"] if force else []), self.remote,
                      f"{sha}:refs/heads/{branch}", env=self._auth())

    def delete(self, branch: str) -> None:
        self.repo.run("push", "-q", self.remote, f":refs/heads/{branch}", env=self._auth(),
                      check=False)

    def snapshot(self, worktree: Path, base_tree: str) -> str:
        """The tree of a directory an agent worked in. `.gitignore` files are honoured, so
        caches and build output stay out."""
        with tempfile.TemporaryDirectory(prefix="factory-index-") as tmp:
            env = dict(os.environ, GIT_DIR=str(self.path.resolve()),
                       GIT_WORK_TREE=str(worktree), GIT_INDEX_FILE=str(Path(tmp) / "index"),
                       GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0", LC_ALL="C")

            def git(*args: str) -> str:
                done = subprocess.run(
                    ["git", "-c", "core.autocrlf=false", "-c", "core.fileMode=true",
                     "-c", "core.symlinks=true", "-c", "core.bare=false", *args],
                    cwd=worktree, env=env, capture_output=True)
                if done.returncode != 0:
                    raise GitError(f"git {args[0]}: {done.stderr.decode(errors='replace')[:400]}")
                return done.stdout.decode().strip()

            git("read-tree", base_tree)
            git("add", "--all", "--", ".")
            return git("write-tree")

    def commit(self, tree: str, parent: str, message: str, *more_parents: str) -> str:
        name, email = self.identity
        env = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
               "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}
        parents = [arg for sha in (parent, *more_parents) for arg in ("-p", sha)]
        done = self.repo.run("commit-tree", tree, *parents, stdin=message.encode(), env=env)
        return done.stdout.decode().strip()


class Hub:
    """What the daemon does on GitHub, as the agent App."""

    def __init__(self, target: RepoConfig, client: Client) -> None:
        self.target, self.client = target, client

    def ensure_pr(self, head: str, base: str, title: str, body: str) -> int:
        owner = self.target.repo.split("/")[0]
        query = urllib.parse.urlencode({"head": f"{owner}:{head}", "base": base, "state": "open"})
        existing = self.client.get(f"/pulls?{query}")
        if existing:
            return existing[0]["number"]
        status, data = self.client.request("POST", "/pulls", {"head": head, "base": base,
                                                              "title": title, "body": body})
        if status != 201:
            raise RuntimeError(f"could not open a pull request from {head}: {data}")
        return data["number"]

    def post_review(self, number: int, sha: str, body: str) -> None:
        status, data = self.client.request("POST", f"/pulls/{number}/reviews",
                                           {"commit_id": sha, "event": "COMMENT", "body": body})
        if status != 200:
            raise RuntimeError(f"could not post the review on #{number}: {data}")

    def update_pr(self, number: int, body: str, title: str | None = None) -> None:
        self.client.request("PATCH", f"/pulls/{number}",
                            {"body": body, **({"title": title} if title else {})})

    def pull(self, number: int) -> dict | None:
        """Where a pull request stands, or None if GitHub could not say."""
        status, data = self.client.request("GET", f"/pulls/{number}")
        if status != 200:
            return None
        return {"state": data["state"], "merged": bool(data.get("merged")),
                "head": data["head"]["sha"], "body": data.get("body") or ""}

    def approved(self, number: int, sha: str, owners) -> bool:
        """Whether an owner's latest review approves exactly this commit."""
        approving = {login.lower() for login in self.client.approving_logins(number, sha)}
        return bool(approving & {owner.lower() for owner in owners})

    def owner_words(self, number: int, since: str | None, owners) -> list[tuple[str, str]]:
        """What the owners wrote on an issue or pull request after `since`, oldest first,
        as (time, text): comments, and reviews that are not approvals."""
        names = {owner.lower() for owner in owners}
        since = since or ""
        found = []

        def take(item: dict, at_key: str) -> None:
            body, at = (item.get("body") or "").strip(), item.get(at_key) or ""
            if (item.get("user") or {}).get("login", "").lower() in names and body and at > since:
                found.append((at, body))

        for comment in self.client.pages(f"/issues/{number}/comments"):
            take(comment, "created_at")
        status, reviews = self.client.request("GET", f"/pulls/{number}/reviews?per_page=100")
        if status == 200:  # a pull request, not an issue
            for review in reviews:
                if review.get("state") != "APPROVED":
                    take(review, "submitted_at")
            for comment in self.client.pages(f"/pulls/{number}/comments"):
                take({**comment, "body": f"On `{comment.get('path')}`: {comment.get('body')}"},
                     "created_at")
        return sorted(found)

    def comment(self, number: int, body: str) -> str | None:
        """Post a comment. Returns GitHub's time for it."""
        status, data = self.client.request("POST", f"/issues/{number}/comments", {"body": body})
        return data.get("created_at") if status == 201 and isinstance(data, dict) else None

    def label(self, number: int, label: str) -> None:
        self.client.request("POST", f"/issues/{number}/labels", {"labels": [label]})

    def unlabel(self, number: int, label: str) -> None:
        self.client.request("DELETE", f"/issues/{number}/labels/{urllib.parse.quote(label)}")

    def open_requests(self) -> list[dict]:
        """Open issues that carry the request label."""
        query = urllib.parse.urlencode({"state": "open", "labels": REQUEST_LABEL})
        return [issue for issue in self.client.pages(f"/issues?{query}")
                if "pull_request" not in issue]

    def issue(self, number: int) -> dict | None:
        status, data = self.client.request("GET", f"/issues/{number}")
        return data if status == 200 and "pull_request" not in data else None

    def issue_text(self, number: int) -> str | None:
        data = self.issue(number)
        if data is None:
            return None
        return f"{data.get('title', '')}\n\n{data.get('body') or ''}".strip()

    def open_issue(self, title: str, body: str, labels: list[str]) -> int | None:
        status, data = self.client.request("POST", "/issues", {"title": title, "body": body,
                                                               "labels": labels})
        return data["number"] if status == 201 else None

    def close_issue(self, number: int) -> None:
        self.client.request("PATCH", f"/issues/{number}", {"state": "closed"})


def bot_identity(slug: str) -> tuple[str, str]:
    """The name and address GitHub attributes an App's commits to."""
    login = f"{slug}[bot]"
    status, data = call("GET", f"/users/{urllib.parse.quote(login)}")
    prefix = f"{data['id']}+" if status == 200 and isinstance(data, dict) and "id" in data else ""
    return login, f"{prefix}{login}@users.noreply.github.com"


def remove_placeholders(worktree: Path, known: set[str], keep) -> list[str]:
    """Delete the empty files Claude Code's sandbox leaves in a working directory.

    To stop a command writing files such as `.bashrc` or `.mcp.json`, the sandbox
    mounts over those names and leaves an empty file behind for each. They are not the
    builder's work. An empty file that was not there before is removed unless it sits
    where the component may write, which is where a builder might mean one."""
    removed = []
    for path in sorted(worktree.rglob("*")):
        relative = path.relative_to(worktree).as_posix()
        if path.is_symlink() or not path.is_file() or relative in known or keep(relative):
            continue
        if path.stat().st_size == 0:
            path.chmod(0o644)
            path.unlink()
            removed.append(relative)
    return removed


class Daemon(RequestSteps, CheckSteps, DecisionSteps, LandingSteps):
    def __init__(self, config: Config, store: st.Store, agents, *, scanner: Scanner,
                 state_root: Path, hubs=None, workshops=None, gate=None, images=None,
                 runners=None, log=print) -> None:
        """`hubs(target)` and `workshops(target)` build the GitHub and git sides for a
        target; `gate(target, pr)` returns the gate's decision as a dict; `images(repo,
        contract, trusted)` names the container image an agent runs in; `runners(repo,
        contract, trusted)` gives what runs a check on a tree. All have real defaults and
        are replaced in tests."""
        self.config, self.store, self.agents, self.scanner = config, store, agents, scanner
        self.state_root = state_root
        self._hubs, self._workshops = hubs, workshops
        self._gate = gate or self._run_gate
        self._images = images or (lambda repo, contract, trusted:
                                  PodmanRunner(repo, contract, trusted).image())
        self._runners = runners or PodmanRunner
        self._log = log
        self._cache: dict[str, tuple[Workshop, Hub]] = {}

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

    def sides(self, target: RepoConfig) -> tuple[Workshop, Hub]:
        if target.name not in self._cache:
            self._cache[target.name] = (self._workshops(target), self._hubs(target))
        return self._cache[target.name]

    def _run_gate(self, target: RepoConfig, number: int) -> dict:
        """Run the gate as its own process: the daemon never loads the gate's key."""
        env = dict(os.environ)
        if self.config.path:
            env["FACTORY_CONFIG"] = str(self.config.path)
        done = subprocess.run(
            [sys.executable, "-m", "factory.cli", "gate", "run", "--target", target.name,
             "--pr", str(number), "--json"], capture_output=True, text=True, env=env,
            timeout=4 * 3600)
        try:
            return json.loads(done.stdout.strip().splitlines()[-1])
        except (IndexError, json.JSONDecodeError):
            return {"state": "error", "reasons": [(done.stderr or done.stdout)[-500:].strip()]}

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

    def run_claude(self, target: str, slug: str, component: str, stage: str, *, prompt: str,
                   schema: dict, outcomes=None, worktree: Path | None = None,
                   image: str | None = None, attempt: int = 1):
        """One Claude run that answers in a schema, recorded like any other run. None
        when Claude's queue is parked, or this run met the usage limit and parked it."""
        if self.store.parked("claude"):
            return None
        route = self.config.routes[stage]
        model = route.model(attempt)
        run_id = self.store.start_run(target, slug, component, stage, attempt, route.harness,
                                      model)
        log = self.state_root / "runs" / f"{run_id:05d}-{stage}-{slug}.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        self._log(f"{time.strftime('%H:%M:%S')} {target}/{slug}: {stage} with {model}")
        result = self.agents.claude_task(
            job=stage, model=model, prompt=prompt, schema=schema, outcomes=outcomes,
            worktree=worktree, log=log, **({"image": image} if image else {}))
        if self.config.measure_quota and result.failure != "usage_limit" and (
                result.quota_after is None or result.quota_after == result.quota_before):
            result.quota_after = self.agents.claude_quota() or result.quota_after
        self._finish(run_id, result)
        if result.failure == "usage_limit":
            until = result.resets_at or time.time() + DEFAULT_PARK_SECONDS
            self.store.park("claude", until, result.summary or "usage limit")
            self._log(f"Claude's usage limit is reached; parked until "
                      f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(until))}")
            return None
        return result

    def agy_ready(self) -> tuple[bool, dict | None]:
        """Whether a Gemini run may start, and the usage windows as they stand. Parks
        Google's queue when a window is nearly used up."""
        if self.store.parked("agy"):
            return False, None
        before = self.agents.agy_quota()
        low = [(name, window) for name, window in (before or {}).items()
               if window.get("remaining") is not None and window["remaining"] < LOW_QUOTA]
        if low:
            name, window = low[0]
            until = window.get("resets_at") or time.time() + DEFAULT_PARK_SECONDS
            self.store.park("agy", until, f"Google's {name} window is used up")
            self._log("Google's usage window is used up; Gemini runs are parked")
            return False, before
        return True, before

    def park_agy(self, before: dict | None, result) -> None:
        window = (before or {}).get("five_hour") or {}
        until = window.get("resets_at") or time.time() + DEFAULT_PARK_SECONDS
        self.store.park("agy", until, result.summary or "usage limit")
        self._log("Google's usage limit is reached; Gemini runs are parked")

    def run_agy(self, target: str, slug: str, component: str, stage: str, *, prompt: str,
                schema: dict, worktree: Path, image: str, env: dict | None = None,
                cpus: float = 2, memory_gb: float = 4, attempt: int = 1):
        """One Gemini run that answers in a schema and may write in `worktree`. None
        when Google's queue is parked."""
        ready, before = self.agy_ready()
        if not ready:
            return None
        route = self.config.routes[stage]
        model = route.model(attempt)
        run_id = self.store.start_run(target, slug, component, stage, attempt, route.harness,
                                      model)
        log = self.state_root / "runs" / f"{run_id:05d}-{stage}-{slug}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        self._log(f"{time.strftime('%H:%M:%S')} {target}/{slug}: {stage} with {model}")
        result = self.agents.agy_task(
            job=stage, model=model, prompt=prompt, schema=schema, worktree=worktree,
            image=image, env=env or {}, cpus=cpus, memory_gb=memory_gb, log=log)
        result.quota_before = before
        result.quota_after = self.agents.agy_quota() if self.config.measure_quota else None
        self._finish(run_id, result)
        if result.failure == "usage_limit":
            self.park_agy(before, result)
            return None
        return result

    # -- the loop --------------------------------------------------------------------
    def refresh(self) -> None:
        """Fetch every repository that has work in progress, once."""
        names = {request.target for request in self.store.requests(st.R_ACTIVE)}
        names |= {target for target, _slug in self.store.features()}
        fetched: set[str] = set()
        for name in sorted(names):
            target = self.config.target(name)
            if target.repo not in fetched:
                self.sides(target)[0].fetch()
                fetched.add(target.repo)

    def step(self) -> bool:
        """Do one thing for the first piece of work that can move. False when nothing
        can: everything is finished, parked, or waiting for the owner."""
        if self.discover():
            return True
        self.refresh()
        steps = {st.R_NEW: self.plan_step, st.R_QUESTIONS: self.plan_step,
                 st.R_DRAFTING: self.draft_step, st.R_BRIEF: self.brief_step,
                 st.R_SYNC: self.sync_step, st.R_ACCEPTANCE: self.acceptance_step}
        for request in self.store.requests(st.R_ACTIVE):
            if request.state in steps and steps[request.state](request):
                return True
        for target_name, slug in self.store.features():
            target = self.config.target(target_name)
            request = self.store.request_for(target_name, slug)
            if request is not None and request.state != st.R_BUILDING:
                continue  # landed, stopped, or past building
            feature = self.load_feature(target, slug)
            if feature is None:
                continue
            merged = set()
            states = {}
            for component in feature.plan.components:
                state = self.store.component(target.name, slug, component.name)
                if state.state != st.MERGED and self.promoted(feature, component.name):
                    state.state, state.note = st.MERGED, "merged on GitHub"
                    self.store.save(state)
                states[component.name] = state
                if state.state == st.MERGED:
                    merged.add(component.name)
            for component in feature.plan.components:
                state = states[component.name]
                if state.state == st.MERGED:
                    continue
                if state.state == st.DECISION:
                    decision = self.store.active_decision(target.name, slug, component.name)
                    if decision is not None and self.decision_step(feature, state, decision):
                        return True
                    continue
                if not set(component.depends_on) <= merged:
                    continue
                handler = {st.READY: self.build, st.GATE: self.gate_step,
                           st.REVIEW: self.review_step}[state.state]
                if handler(feature, state):
                    return True
            if request is not None and len(merged) == len(feature.plan.components) \
                    and self.land(request, feature):
                return True
        return False

    def run(self, until_idle: bool = False, interval: int = 60, max_steps: int | None = None
            ) -> None:
        steps = 0
        while max_steps is None or steps < max_steps:
            if self.step():
                steps += 1
                continue
            if until_idle:
                return
            time.sleep(interval)

    def pending(self) -> list[st.ComponentState]:
        """Components that are neither merged nor waiting for the owner."""
        waiting = []
        for target_name, slug in self.store.features():
            feature = self.load_feature(self.config.target(target_name), slug)
            for component in (feature.plan.components if feature else ()):
                state = self.store.component(target_name, slug, component.name)
                if state.state not in (st.MERGED, st.DECISION):
                    waiting.append(state)
        return waiting

    # -- build -----------------------------------------------------------------------
    def start_tree(self, feature: Feature, state: st.ComponentState) -> tuple[str, str | None]:
        """The tree a builder starts from, and a note if an earlier attempt was dropped.

        A first attempt starts from the feature branch. A retry starts from the earlier
        attempt, brought up to date. In both, every protected path is put back to the
        trusted branch's version, and the component's acceptance checks are copied in
        from the approved brief."""
        repo = self.sides(feature.target)[0].repo
        tip_tree = repo.tree(feature.tip)
        base, note = tip_tree, None
        if state.head and self.sides(feature.target)[0].has(state.head):
            if repo.is_ancestor(feature.tip, state.head):
                base = repo.tree(state.head)
            else:
                merged = repo.merge_tree(feature.tip, state.head)
                if merged:
                    base = merged
                else:
                    note = ("The earlier attempt conflicted with components that merged "
                            "since, so this attempt starts again from the feature branch.")
        tip_files, base_files = repo.files(tip_tree), repo.files(base)
        changes: list = []
        for path in sorted(set(tip_files) | set(base_files)):
            if not feature.contract.is_protected(path):
                continue
            if path not in tip_files:
                changes.append(path)
            elif base_files.get(path) != tip_files[path]:
                changes.append((*tip_files[path], path))
        for row in feature.plan.promoted_by(state.component):
            changes.append(("100644", tip_files[row.staged][1], row.final))
        return repo.build_tree(base, changes), note

    def build(self, feature: Feature, state: st.ComponentState) -> bool:
        if self.store.parked("claude"):
            return False
        attempt = state.attempts + 1
        if attempt > self.config.max_attempts:
            self.decide(feature, state, "exhausted",
                        f"{self.config.max_attempts} attempts did not pass the gate. The last "
                        f"refusal:\n\n{state.feedback or state.note or ''}")
            return True
        workshop, hub = self.sides(feature.target)
        repo, contract, plan = workshop.repo, feature.contract, feature.plan
        component = plan.component(state.component)
        klass = plan.component_class(component.name, contract)
        route = self.config.routes[f"build.{klass}"]
        model = route.model(attempt)

        start, restart_note = self.start_tree(feature, state)
        feedback = "\n\n".join(x for x in (restart_note, state.feedback) if x) or None
        request = hub.issue_text(plan.request) if plan.request else None
        prompt = builder_prompt(contract, plan, component.name, feature.brief, request, feedback)
        image = self._images(repo, contract, feature.tip)

        scratch = Path(tempfile.mkdtemp(prefix="factory-build-"))
        worktree = scratch / "work"
        repo.export(start, worktree)
        system_file = None
        trusted_rules = repo.read(feature.tip, "CLAUDE.md")
        if trusted_rules is not None:
            system_file = scratch / "CLAUDE.md"
            system_file.write_bytes(trusted_rules)
        env = {}
        if contract.environment.seed_env:
            env[contract.environment.seed_env] = str(int(time.time()) % 2**31)

        run_id = self.store.start_run(state.target, state.slug, state.component, "build",
                                      attempt, route.harness, model)
        log = self.state_root / "runs" / f"{run_id:05d}-build-{state.slug}-{state.component}.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        self.say(f"build attempt {attempt} with {model} ({klass})", state)
        try:
            result = self.agents.build(
                image=image, worktree=worktree, model=model, prompt=prompt,
                system_file=system_file, env=env, cpus=contract.environment.cpus,
                memory_gb=contract.environment.memory_gb + 2, log=log)
            if self.config.measure_quota and result.failure != "usage_limit" and (
                    result.quota_after is None or result.quota_after == result.quota_before):
                result.quota_after = self.agents.claude_quota() or result.quota_after
            self._finish(run_id, result)
            return self.after_build(feature, state, attempt, result, worktree, start)
        finally:
            self.discard(scratch)

    def after_build(self, feature: Feature, state: st.ComponentState, attempt: int, result,
                    worktree: Path, start: str) -> bool:
        workshop, hub = self.sides(feature.target)
        repo, plan = workshop.repo, feature.plan
        component = plan.component(state.component)
        if result.failure == "usage_limit":
            until = result.resets_at or time.time() + DEFAULT_PARK_SECONDS
            self.store.park("claude", until, result.summary or "usage limit")
            self.say(f"Claude's usage limit is reached; parked until "
                     f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(until))}", state)
            return True  # the attempt is not counted; it resumes after the reset
        state.attempts = attempt
        if not result.ok:
            state.feedback = (f"The previous run ended without a result ({result.failure}): "
                              f"{result.summary}")
            state.note = f"attempt {attempt}: {result.failure}"
            self.store.save(state)
            self.say(f"attempt {attempt} failed: {result.failure}: {result.summary[:200]}", state)
            return True
        if result.outcome in ("blocked", "check_wrong"):
            reason = str(result.detail.get("reason") or result.summary)
            what = ("says acceptance check " + str(result.detail.get("row", "?")) + " is wrong"
                    if result.outcome == "check_wrong" else "could not finish inside the limits")
            self.decide(feature, state, result.outcome, f"The builder {what}.",
                        agent_text=reason)
            return True

        removed = remove_placeholders(
            worktree, set(repo.files(start)),
            lambda p: feature.contract.is_test(p) or matches_any(p, component.paths))
        tree = workshop.snapshot(worktree, start)
        if tree == repo.tree(feature.tip):
            state.feedback = "The previous run reported that it was done but changed nothing."
            state.note = f"attempt {attempt}: no change"
            self.store.save(state)
            self.say("the builder changed nothing", state)
            return True
        message = (f"{state.slug}: {state.component}\n\n{result.summary.strip()}\n\n"
                   f"Built by {result.model}, attempt {attempt}.\n")
        commit = workshop.commit(tree, feature.tip, message)

        # Nothing an agent produced is published before it has been searched.
        leaks = self.scanner.scan_commit(repo, feature.tip, commit)
        leaks += self.scanner.scan(result.text, "the builder's reply")
        if leaks:
            state.head = None
            found = "; ".join(sorted({str(leak) for leak in leaks}))
            self.decide(feature, state, "credential", "The builder's output held a credential, "
                        f"so nothing was pushed and the run was stopped. Found: {found}.")
            return True

        branch = feature.target.work_branch(state.slug, state.component)
        workshop.push(commit, branch)
        marker = RUN_MARKER.format(target=state.target, slug=state.slug,
                                   component=state.component)
        body = (f"{result.summary.strip()}\n\nComponent `{state.component}` of `{state.slug}`, "
                f"built by {result.model} (attempt {attempt}). The gate decides whether it "
                f"merges.\n\n{marker}")
        state.pr = hub.ensure_pr(branch, feature.branch, f"{state.slug}: {state.component}", body)
        state.state, state.head, state.feedback = st.GATE, commit, None
        state.note = f"attempt {attempt} pushed" + (f"; dropped {len(removed)} sandbox "
                                                    "placeholder files" if removed else "")
        self.store.save(state)
        self.say(f"pushed {commit[:10]} as #{state.pr}", state)
        return True

    # -- gate --------------------------------------------------------------------------
    def gate_step(self, feature: Feature, state: st.ComponentState) -> bool:
        workshop, _hub = self.sides(feature.target)
        verdict = self._gate(feature.target, state.pr)
        outcome = verdict.get("state")
        reasons = [str(r) for r in verdict.get("reasons") or []]
        if outcome == "green":
            if not verdict.get("merged"):
                state.note = "green; GitHub has not merged it yet"
                self.store.save(state)
                return False
            state.state, state.note = st.MERGED, f"merged as #{state.pr}"
            self.store.save(state)
            workshop.delete(feature.target.work_branch(state.slug, state.component))
            self.say(f"merged (#{state.pr}) after {state.attempts} attempt(s)", state)
            return True
        if outcome == "pending" and verdict.get("waiting") == "reviewer":
            state.state, state.note = st.REVIEW, "checks passed; waiting for the reviewer"
            self.store.save(state)
            self.say("checks passed", state)
            return True
        if outcome == "pending":
            return self.resync(feature, state)
        if outcome == "review":
            why = "\n".join(f"- {r}" for r in verdict.get("review_reasons") or [])
            self.decide(feature, state, "review_mode", "Every check passed, but the change "
                        "touches paths the repository's checks do not cover well enough to "
                        f"merge alone:\n\n{why}")
            return True
        if outcome != "failed":
            state.note = f"the gate could not run: {'; '.join(reasons)[:300]}"
            self.store.save(state)
            self.say(state.note, state)
            return False

        tails = [f"Output of `{c['id']}`:\n\n```\n{c['tail']}\n```"
                 for c in verdict.get("checks") or [] if not c.get("passed") and c.get("tail")]
        feedback = "\n".join(f"- {r}" for r in reasons) + ("\n\n" + "\n\n".join(tails)
                                                           if tails else "")
        self.say(f"refused by the gate: {'; '.join(reasons)[:300]}", state)
        if state.blocks >= 2:
            self.decide(feature, state, "blocked_twice",
                        "The reviewer blocked this component twice.\n\n" + feedback)
        elif state.attempts >= self.config.max_attempts:
            self.decide(feature, state, "exhausted", f"{state.attempts} attempts did not pass "
                        f"the gate. The last refusal:\n\n{feedback}")
        else:
            state.state, state.feedback, state.note = st.READY, feedback, "refused by the gate"
            self.store.save(state)
        return True

    def resync(self, feature: Feature, state: st.ComponentState) -> bool:
        """The feature branch moved under an open pull request: put the change on top."""
        workshop, _hub = self.sides(feature.target)
        repo = workshop.repo
        if repo.is_ancestor(feature.tip, state.head):
            state.note = "waiting for the gate"
            self.store.save(state)
            return False
        merged = repo.merge_tree(feature.tip, state.head)
        if merged is None:
            state.state, state.note = st.READY, "conflict with the feature branch"
            state.feedback = ("Other components merged while this one waited, and the change "
                              "no longer applies on top of them.")
            self.store.save(state)
            self.say("conflicts with the feature branch; back to the builder", state)
            return True
        message = repo.text("log", "-1", "--format=%B", state.head)
        commit = workshop.commit(merged, feature.tip, message)
        if self.scanner.scan_commit(repo, feature.tip, commit):
            self.decide(feature, state, "credential", "A credential was found while bringing "
                        "the change up to date. Nothing was pushed.")
            return True
        workshop.push(commit, feature.target.work_branch(state.slug, state.component))
        state.head, state.note = commit, "brought up to date with the feature branch"
        self.store.save(state)
        self.say(f"brought up to date as {commit[:10]}", state)
        return True

    # -- review ------------------------------------------------------------------------
    def review_step(self, feature: Feature, state: st.ComponentState) -> bool:
        if self.store.parked("agy"):
            return False
        workshop, hub = self.sides(feature.target)
        repo, plan = workshop.repo, feature.plan
        ready, before = self.agy_ready()
        if not ready:
            return True  # the queue was parked just now

        route = self.config.routes["review"]
        model = route.model(1)
        entries = repo.diff(feature.tip, state.head)
        changed = {entry.path for entry in entries}
        diff = repo.run("diff", "-U20", "--no-color", "--no-ext-diff", "--no-textconv",
                        "--no-renames", feature.tip, state.head).stdout.decode("utf-8", "replace")
        acceptance = {row.final: (repo.read(feature.tip, row.staged) or b"").decode(
            "utf-8", "replace") for row in plan.promoted_by(state.component)}
        prompt = reviewer_prompt(plan, state.component, feature.brief, acceptance,
                                 diff if len(diff.encode()) <= INLINE_DIFF_BYTES else None)

        scratch = Path(tempfile.mkdtemp(prefix="factory-review-"))
        try:
            tree_dir, review_dir = scratch / "tree", scratch / "review"
            repo.export(repo.tree(feature.tip), tree_dir)
            review_dir.mkdir()
            (review_dir / "change.diff").write_text(diff, encoding="utf-8")
            (review_dir / "brief.md").write_text(feature.brief, encoding="utf-8")
            attempt = state.blocks + state.review_failures + 1
            run_id = self.store.start_run(state.target, state.slug, state.component, "review",
                                          attempt, route.harness, model)
            log = self.state_root / "runs" / \
                f"{run_id:05d}-review-{state.slug}-{state.component}.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            self.say(f"review with {model}", state)
            result = self.agents.review(tree=tree_dir, review_dir=review_dir, model=model,
                                        prompt=prompt, changed=changed, log=log)
            result.quota_before = before
            result.quota_after = self.agents.agy_quota() if self.config.measure_quota else None
            self._finish(run_id, result)
        finally:
            self.discard(scratch)

        if result.failure == "usage_limit":
            self.park_agy(before, result)
            return True
        if not result.ok:
            state.review_failures += 1
            state.note = f"review failed ({result.failure}): {result.summary[:200]}"
            self.say(state.note, state)
            if state.review_failures >= MAX_REVIEW_FAILURES:
                self.decide(feature, state, "reviewer_failed", "The reviewer could not complete "
                            f"after {state.review_failures} tries. Last: {result.summary[:500]}")
            else:
                self.store.save(state)
            return True

        findings = result.detail.get("findings") or []
        lines = [f"- `{f['file']}` line {f['line']}, {f['ground'].replace('_', ' ')} "
                 f"({GROUNDS[f['ground']].split(',')[0]}): {f['explanation']}" for f in findings]
        if findings:
            body = ("**Reviewer: blocked.** " + result.detail.get("summary", "") + "\n\n"
                    + "\n".join(lines) + f"\n\nReviewed by {model}. A reviewer can block and "
                    f"cannot approve.\n\n{REVIEW_BLOCK}")
        else:
            body = ("**Reviewer: no blocking finding.** " + result.detail.get("summary", "")
                    + f"\n\nReviewed by {model}. A reviewer can block and cannot approve.\n\n"
                    + REVIEW_PASS)
        if self.scanner.scan(body, "the review") or self.scanner.scan(result.text, "the review"):
            self.decide(feature, state, "credential", "The reviewer's output held a "
                        "credential, so it was not posted and the run was stopped.")
            return True
        hub.post_review(state.pr, state.head, body)
        if findings:
            state.blocks += 1
        state.state = st.GATE
        state.note = "reviewer blocked" if findings else "reviewer raised nothing"
        self.store.save(state)
        self.say(state.note + (f": {lines[0][:200]}" if lines else ""), state)
        return True


def make_daemon(config: Config, log=print) -> Daemon:
    """The daemon with its real sides: GitHub through the agent App, agents in containers."""
    from factory.agents import Agents
    from factory.credentials import load_secrets
    from factory.github import App, state_dir
    from factory.sandbox import Sandbox

    app = App("agent")
    identity = bot_identity(app.record["slug"])
    state = state_dir()
    secrets = load_secrets()
    return Daemon(
        config, st.Store(state / "factory.db"),
        Agents(Sandbox(), secrets.get("CLAUDE_CODE_OAUTH_TOKEN")),
        scanner=Scanner(secrets), state_root=state, log=log,
        hubs=lambda target: Hub(target, Client(target.repo, app.token)),
        workshops=lambda target: Workshop(
            target, state / "daemon" / f"{target.repo.replace('/', '--')}.git", app.token,
            identity=identity))


def quota_report(store: st.Store) -> dict:
    """Quota per merged component, by builder model (design sections 2.6.4 and 2.9).

    A component is counted under the model whose build merged. Everything spent on its
    earlier attempts is charged to it too, under the model that spent it."""
    merged = {(c.target, c.slug, c.component) for c in store.components() if c.state == st.MERGED}
    builders: dict[str, dict] = {}
    reviews = {"runs": 0, "seconds": 0.0, "weekly_share": 0.0, "five_hour_share": 0.0,
               "blocks": 0}
    final_model: dict[tuple, str] = {}
    for run in store.runs():
        key = (run["target"], run["slug"], run["component"])
        if key not in merged or run["finished_at"] is None:
            continue
        before, after = run["quota_before"] or {}, run["quota_after"] or {}
        if run["stage"] == "build":
            row = builders.setdefault(run["model"], {
                "runs": 0, "seconds": 0.0, "cost_usd": 0.0, "weekly_share": 0.0,
                "five_hour_share": 0.0, "output_tokens": 0, "merged": 0})
            row["runs"] += 1
            row["seconds"] += run["seconds"] or 0
            row["cost_usd"] += run["cost_usd"] or 0
            for name, field in (("seven_day", "weekly_share"), ("five_hour", "five_hour_share")):
                a, b = (after.get(name) or {}).get("used"), (before.get(name) or {}).get("used")
                if a is not None and b is not None and a >= b:
                    row[field] += a - b
            for used in ((run["usage"] or {}).get("models") or {}).values():
                row["output_tokens"] += used.get("output", 0)
            if run["ok"] and run["outcome"] == "done":
                final_model[key] = run["model"]
        elif run["stage"] == "review":
            reviews["runs"] += 1
            reviews["seconds"] += run["seconds"] or 0
            reviews["blocks"] += run["outcome"] == "block"
            for name, field in (("weekly", "weekly_share"), ("five_hour", "five_hour_share")):
                a = (after.get(name) or {}).get("remaining")
                b = (before.get(name) or {}).get("remaining")
                if a is not None and b is not None and b >= a:
                    reviews[field] += b - a
    for model in final_model.values():
        builders[model]["merged"] += 1
    return {"merged_components": len(merged), "builders": builders, "reviews": reviews}
