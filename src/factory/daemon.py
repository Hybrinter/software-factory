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

It can be stopped at any moment (design section 2.6.2). Every step first does what is
safe to do twice (push a commit, find or open a pull request, ask the gate) and then
saves, in one transaction, where the work now stands together with anything it has to
tell the owner. What it has to tell is sent afterwards, each message with a hidden
marker, so a message is neither lost nor posted twice.
"""

from __future__ import annotations

import base64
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
from dataclasses import dataclass
from pathlib import Path

from factory import credit
from factory import store as st
from factory.config import Config, RepoConfig
from factory.contract import Contract, ContractError
from factory.credentials import Scanner
from factory.decisions import DecisionSteps
from factory.explore import ExploreSteps
from factory.gate import read_contract, read_plan
from factory.git import GitError, Repo
from factory.github import Client, GitHubError, call
from factory.globs import matches_any
from factory.intake import REQUEST_LABEL
from factory.landing import LandingSteps
from factory.onboard import OnboardSteps
from factory.pipeline import CheckSteps, RequestSteps
from factory.plan import Plan, PlanError, holds_output
from factory.prompts import (
    CONDENSE_SCHEMA,
    GROUNDS,
    builder_prompt,
    condense_prompt,
    reviewer_prompt,
)
from factory.runner import PodmanRunner, data_problem
from factory.sandbox import PROXY_IMAGE, Mount
from factory.service import REVIEW_BLOCK, REVIEW_PASS, REVIEW_SAME_VENDOR
from factory.upkeep import UpkeepSteps

RUN_MARKER = "<!-- factory:run target={target} slug={slug} component={component} -->"
INLINE_DIFF_BYTES = 60_000
LOW_QUOTA = 0.02  # park a vendor when less than this share of a window is left
AGY_QUOTA_CACHE_SECONDS = 30.0
DEFAULT_PARK_SECONDS = 3600
MAX_REVIEW_FAILURES = 3
OUTBOX_TRIES = 20  # times a message is tried before it is given up
CONDENSE_FROM_BYTES = 4000  # a failed check's output is condensed when longer than this
CONDENSE_MAX_BYTES = 60_000
STUCK_AFTER = 3  # errors in a row on one piece of work before the owner is told
SESSION = "daemon"  # labels the containers a daemon started, so the next start can clear them


def transient(err: BaseException) -> bool:
    """An error that says the network or GitHub is unavailable, not that anything is
    wrong with one piece of work."""
    if isinstance(err, GitHubError):
        return err.status >= 500 or err.status in (403, 429)
    return isinstance(err, (urllib.error.URLError, TimeoutError, ConnectionError))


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


def _local_remote_sig(remote: str) -> tuple | None:
    """Cheap ref fingerprint when `remote` is a local git directory."""
    p = Path(remote)
    if not p.is_dir():
        return None
    git_dir = p / ".git" if (p / ".git").is_dir() else p
    items = []
    heads = git_dir / "refs" / "heads"
    if heads.is_dir():
        for dirpath, _dirnames, filenames in os.walk(heads):
            for name in sorted(filenames):
                fp = Path(dirpath) / name
                try:
                    st_info = fp.stat()
                    items.append((fp.relative_to(git_dir).as_posix(), st_info.st_mtime_ns,
                                  st_info.st_size, fp.read_bytes()))
                except OSError:
                    return None
    packed = git_dir / "packed-refs"
    if packed.is_file():
        try:
            st_info = packed.stat()
            items.append(("packed-refs", st_info.st_mtime_ns, st_info.st_size, None))
        except OSError:
            return None
    return tuple(sorted(items))


class Workshop:
    """The daemon's own clone of a repository, and its pushes as the agent App."""

    def __init__(self, target: RepoConfig, path: Path, token_source=None,
                 remote: str | None = None, identity: tuple[str, str] | None = None) -> None:
        self.target, self.path, self.token_source = target, path, token_source
        self.remote = remote or f"https://github.com/{target.repo}.git"
        self.identity = identity or ("factory-agent", "factory-agent@users.noreply.github.com")
        self.repo = Repo(path)
        self._lock = threading.RLock()
        self._local_remote_sig: tuple | None = None

    def _auth(self) -> dict[str, str]:
        if self.token_source is None:
            return {}
        # The token goes in through the environment, never the command line.
        basic = base64.b64encode(f"x-access-token:{self.token_source()}".encode()).decode()
        return {"GIT_CONFIG_COUNT": "2",
                "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
                "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
                "GIT_CONFIG_KEY_1": "credential.helper", "GIT_CONFIG_VALUE_1": ""}

    @property
    def is_local(self) -> bool:
        return Path(self.remote).is_dir()

    def fetch(self) -> None:
        with self._lock:
            if not self.path.exists():
                self.path.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(["git", "init", "-q", "--bare", str(self.path)], check=True)
                self._local_remote_sig = None
            sig = _local_remote_sig(self.remote)
            if sig is not None and sig == self._local_remote_sig:
                return
            self.repo.run("fetch", "-q", "--prune", "--no-tags", self.remote,
                          "+refs/heads/*:refs/heads/*", env=self._auth())
            if sig is not None:
                self._local_remote_sig = _local_remote_sig(self.remote)

    def tip(self, branch: str) -> str | None:
        if not self.path.exists():
            return None
        sha = self.repo._resolve_loose_ref(f"refs/heads/{branch}")
        if sha is not None:
            return sha
        if not (self.path / "packed-refs").is_file() \
                and not (self.path / "refs" / "heads" / branch).exists():
            return None
        done = self.repo.run("rev-parse", "--verify", "-q", f"refs/heads/{branch}^{{commit}}",
                             check=False)
        return done.stdout.decode().strip() or None

    def has(self, sha: str) -> bool:
        return self.repo.has_commit(sha)

    def push(self, sha: str, branch: str, force: bool = True) -> None:
        with self._lock:
            self.repo.run("push", "-q", *(["--force"] if force else []), self.remote,
                          f"{sha}:refs/heads/{branch}", env=self._auth())
            if self.path.exists():
                self.repo.run("update-ref", f"refs/heads/{branch}", sha, check=False)
            self._local_remote_sig = None

    def delete(self, branch: str) -> None:
        with self._lock:
            self.repo.run("push", "-q", self.remote, f":refs/heads/{branch}", env=self._auth(),
                          check=False)
            if self.path.exists():
                self.repo.run("update-ref", "-d", f"refs/heads/{branch}", check=False)
            self._local_remote_sig = None

    def snapshot(self, worktree: Path, base_tree: str) -> str:
        """The tree of a directory an agent worked in. `.gitignore` files are honoured, so
        caches and build output stay out."""
        with self._lock, tempfile.TemporaryDirectory(prefix="factory-index-") as tmp:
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
        with self._lock:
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

    def review_on(self, number: int, sha: str) -> str | None:
        """The reviewer's result already posted on exactly this commit, if any."""
        found = None
        for review in self.client.pages(f"/pulls/{number}/reviews"):
            body = review.get("body") or ""
            if review.get("commit_id") == sha and (review.get("user") or {}).get("type") == "Bot" \
                    and (REVIEW_PASS in body or REVIEW_BLOCK in body):
                found = body
        return found

    def open_pulls(self) -> list[dict]:
        """Every open pull request, as (number, base, head, sha, same_repo)."""
        repo = self.target.repo.lower()
        return [{"number": pull["number"], "base": pull["base"]["ref"],
                 "head": pull["head"]["ref"], "sha": pull["head"]["sha"],
                 "same_repo": ((pull["head"].get("repo") or {}).get("full_name") or "").lower()
                 == repo}
                for pull in self.client.open_pulls()]

    def find_comment(self, number: int, marker: str) -> str | None:
        """When a comment holding `marker` was posted, or None if there is none."""
        for comment in self.client.pages(f"/issues/{number}/comments"):
            if marker in (comment.get("body") or ""):
                return comment.get("created_at") or "posted"
        return None

    def find_issue(self, marker: str, label: str) -> int | None:
        query = urllib.parse.urlencode({"state": "all", "labels": label})
        for issue in self.client.pages(f"/issues?{query}"):
            if marker in (issue.get("body") or "") and "pull_request" not in issue:
                return issue["number"]
        return None

    def pin(self, number: int) -> bool:
        """Pin an issue to the top of the repository's list. Not every App may."""
        issue = self.issue(number) or {}
        if not issue.get("node_id"):
            return False
        status, data = call("POST", "/graphql", token=self.client.token, body={
            "query": "mutation($id: ID!) { pinIssue(input: {issueId: $id}) "
                     "{ issue { number } } }", "variables": {"id": issue["node_id"]}})
        return status == 200 and isinstance(data, dict) and not data.get("errors")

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


class Daemon(RequestSteps, CheckSteps, DecisionSteps, LandingSteps, UpkeepSteps,
             ExploreSteps, OnboardSteps):
    clock = staticmethod(time.time)

    def __init__(self, config: Config, store: st.Store, agents, *, scanner: Scanner,
                 state_root: Path, hubs=None, workshops=None, gate=None, images=None,
                 runners=None, nightly=None, housekeeping=None, log=print,
                 concurrency: int = 1, fetch_interval: float = 0.0) -> None:
        """`hubs(target)` and `workshops(target)` build the GitHub and git sides for a
        target; `gate(target, pr)` returns the gate's decision as a dict; `images(repo,
        contract, trusted)` names the container image an agent runs in; `runners(repo,
        contract, trusted)` gives what runs a check on a tree; `nightly(target, slugs)`
        runs the nightly stage and returns what it found; `housekeeping()` clears what a
        stopped daemon left on the host. All have real defaults and are replaced in tests."""
        self.config, self.store, self.agents, self.scanner = config, store, agents, scanner
        self.state_root = state_root
        self._hubs, self._workshops = hubs, workshops
        self._gate = gate or self._run_gate
        self._images = images or (lambda repo, contract, trusted:
                                  PodmanRunner(repo, contract, trusted).image())
        self._runners = runners or PodmanRunner
        self._nightly = nightly or self._run_nightly
        self._housekeeping = housekeeping
        self._log = log
        self.concurrency = max(1, concurrency)
        self.fetch_interval = max(0.0, float(fetch_interval))
        self._sides_lock = threading.Lock()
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

    def _gate_command(self, *args: str, timeout: int) -> dict:
        """Run the gate as its own process: the daemon never loads the gate's key."""
        env = dict(os.environ)
        env.setdefault("FACTORY_CHECK_WORKERS", str(self.config.check_workers))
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
        return self._gate_command("nightly", "--target", target.name, *args, timeout=12 * 3600)

    # -- telling the owner -------------------------------------------------------------
    def flush(self) -> None:
        """Do on GitHub what has been saved as still to do, oldest first. Whatever
        cannot be done now is tried again on the next step."""
        for item in self.store.outgoing():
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

    def credit_ready(self) -> bool:
        """Whether a run may be charged to the monthly API credit (design section 2.6.4):
        there is a key, the credit is not known to be spent, and this month's runs have
        cost less than the limit in `factory.yaml`."""
        if not getattr(self.agents, "has_credit", False) or self.store.parked("claude-api"):
            return False
        month = time.mktime(time.strptime(time.strftime("%Y-%m-01"), "%Y-%m-%d"))
        return self.store.credit_spent(month) < self.config.credit_monthly_usd

    def credit_build_ready(self, klass: str, attempt: int) -> bool:
        """Whether this build may run on the API credit (leftover credit, last week)."""
        if not getattr(self.agents, "has_credit", False) or self.store.parked("claude-api"):
            return False
        month = time.mktime(time.strptime(time.strftime("%Y-%m-01"), "%Y-%m-%d"))
        return credit.build_on_credit(
            enabled=self.config.credit_builds_in_last_week, day=self.today(), klass=klass,
            attempt=attempt, spent_usd=self.store.credit_spent(month),
            monthly_usd=self.config.credit_monthly_usd)

    def park_credit(self, why: str) -> None:
        """The credit is spent: nothing more is charged to it until next month."""
        now = time.localtime()
        year, month = (now.tm_year + 1, 1) if now.tm_mon == 12 else (now.tm_year, now.tm_mon + 1)
        until = time.mktime((year, month, 1, 0, 0, 0, 0, 0, -1))
        self.store.park("claude-api", until, why[:300])
        self._log("The API credit is spent; nothing more is charged to it this month")

    def run_claude(self, target: str, slug: str, component: str, stage: str, *, prompt: str,
                   schema: dict, outcomes=None, worktree: Path | None = None,
                   image: str | None = None, attempt: int = 1, **extra):
        """One Claude run that answers in a schema, recorded like any other run. None
        when Claude's queue is parked, or this run met the usage limit and parked it.
        `extra` goes to the run as it is: tools, limits, data mounts."""
        route = self.config.routes[stage]
        credit = route.harness == "claude-api"
        if self.store.parked("claude-api" if credit else "claude"):
            return None
        model = route.model(attempt)
        run_id = self.store.start_run(target, slug, component, stage, attempt, route.harness,
                                      model)
        log = self.state_root / "runs" / f"{run_id:05d}-{stage}-{slug}.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        self._log(f"{time.strftime('%H:%M:%S')} {target}/{slug}: {stage} with {model}")
        result = self.agents.claude_task(
            job=stage, model=model, prompt=prompt, schema=schema, outcomes=outcomes,
            worktree=worktree, log=log, **({"image": image} if image else {}),
            **({"credit": True} if credit else {}), **extra)
        if not credit and self.config.measure_quota and result.failure != "usage_limit" \
                and result.quota_after is None:
            result.quota_after = self.agents.claude_quota() or result.quota_after
        self._finish(run_id, result)
        if credit and result.failure in ("usage_limit", "credit"):
            self.park_credit(result.summary or "the API credit is spent")
            return None
        if result.failure == "usage_limit":
            until = result.resets_at or time.time() + DEFAULT_PARK_SECONDS
            self.store.park("claude", until, result.summary or "usage limit")
            self._log(f"Claude's usage limit is reached; parked until "
                      f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(until))}")
            return None
        return result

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

    def park_agy(self, before: dict | None, result) -> None:
        window = (before or {}).get("five_hour") or {}
        until = window.get("resets_at") or time.time() + DEFAULT_PARK_SECONDS
        self.store.park("agy", until, result.summary or "usage limit")
        self._log("Google's usage limit is reached; Gemini runs are parked")

    def run_agy(self, target: str, slug: str, component: str, stage: str, *, prompt: str,
                schema: dict, worktree: Path, image: str, env: dict | None = None,
                cpus: float = 2, memory_gb: float = 4, attempt: int = 1, data=()):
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
            image=image, env=env or {}, cpus=cpus, memory_gb=memory_gb, log=log,
            **({"data": data} if data else {}))
        result.quota_before = before
        if result.failure == "usage_limit":
            with self._agy_quota_lock:
                self._agy_quota_cache = None
            self._finish(run_id, result)
            self.park_agy(before, result)
            return None
        result.quota_after = (
            self._cached_agy_quota(fresh=True) if self.config.measure_quota else None
        )
        self._finish(run_id, result)
        return result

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
        fetched: set[str] = set()
        for name in sorted(names):
            target = self.config.target(name)
            if target.repo not in fetched:
                self.refresh_target(target, force=force)
                fetched.add(target.repo)

    def step(self) -> bool:
        """Do one thing for the first piece of work that can move. False when nothing
        can: everything is finished, parked, or waiting for the owner."""
        self.flush()
        moved = self.work()
        self.flush()
        return moved

    def work(self) -> bool:
        if self.discover():
            return True
        self.refresh()
        steps = {st.R_NEW: self.plan_step, st.R_QUESTIONS: self.plan_step,
                 st.R_DRAFTING: self.draft_step, st.R_BRIEF: self.brief_step,
                 st.R_SYNC: self.sync_step, st.R_ACCEPTANCE: self.acceptance_step}
        for request in self.store.requests(st.R_ACTIVE):
            # An exploration has one step and no gates.
            step = self.explore_step if request.kind == "explore" else steps.get(request.state)
            if step is not None and self.guarded(
                    f"{request.target}/{request.slug}",
                    lambda request=request, step=step: step(request),
                    (request.target, request.issue)):
                return True
        for target_name, slug in self.store.features():
            request = self.store.request_for(target_name, slug)
            if request is not None and request.state != st.R_BUILDING:
                continue  # landed, stopped, or past building
            if self.guarded(f"{target_name}/{slug}",
                            lambda t=target_name, s=slug, r=request: self.feature_step(t, s, r),
                            (target_name, request.issue) if request else None):
                return True
        return self.upkeep()

    def feature_step(self, target_name: str, slug: str, request: st.RequestState | None) -> bool:
        """Move one component of a feature whose brief has merged, or bring the finished
        feature to the owner."""
        target = self.config.target(target_name)
        feature = self.load_feature(target, slug)
        if feature is None:
            return False
        merged = set()
        states = {}
        for component in feature.plan.components:
            state = self.store.component(target.name, slug, component.name)
            if state.state != st.MERGED and self.promoted(feature, component.name):
                # Merged while the daemon was not looking, or just before it stopped.
                self.sides(target)[0].delete(target.work_branch(slug, component.name))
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
        return request is not None and len(merged) == len(feature.plan.components) \
            and self.land(request, feature)

    def _request_task(self, request: st.RequestState) -> bool:
        steps = {st.R_NEW: self.plan_step, st.R_QUESTIONS: self.plan_step,
                 st.R_DRAFTING: self.draft_step, st.R_BRIEF: self.brief_step,
                 st.R_SYNC: self.sync_step, st.R_ACCEPTANCE: self.acceptance_step}

        def _act() -> bool:
            cur = self.store.request(request.target, request.issue)
            if cur is None or cur.state not in st.R_ACTIVE:
                return False
            step = self.explore_step if cur.kind == "explore" else steps.get(cur.state)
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

    def _concurrent_tasks(self, active_locks: set[str], no_progress: dict[str, float],
                          interval: int, until_idle: bool) -> list[tuple[str, set[str], object]]:
        tasks: list[tuple[str, set[str], object]] = []
        steps = {st.R_NEW: self.plan_step, st.R_QUESTIONS: self.plan_step,
                 st.R_DRAFTING: self.draft_step, st.R_BRIEF: self.brief_step,
                 st.R_SYNC: self.sync_step, st.R_ACCEPTANCE: self.acceptance_step}

        def eligible(work_key: str, locks: set[str]) -> bool:
            if locks & active_locks:
                return False
            since = no_progress.get(work_key)
            if since is not None and (until_idle or (time.monotonic() - since) < interval):
                return False
            return True

        for req in self.store.requests(st.R_ACTIVE):
            step = self.explore_step if req.kind == "explore" else steps.get(req.state)
            if step is None:
                continue
            work_key = f"req:{req.target}/{req.slug}"
            locks = {work_key}
            if req.kind != "explore" and req.state in (st.R_BRIEF, st.R_SYNC, st.R_ACCEPTANCE):
                locks.add(f"fgate:{req.target}/{req.slug}")
            if eligible(work_key, locks):
                tasks.append((work_key, locks, lambda r=req: self._request_task(r)))

        for target_name, slug in self.store.features():
            req = self.store.request_for(target_name, slug)
            if req is not None and req.state != st.R_BUILDING:
                continue
            if f"req:{target_name}/{slug}" in active_locks:
                continue
            target = self.config.target(target_name)
            feature = self.load_feature(target, slug)
            if feature is None:
                continue
            merged: set[str] = set()
            states: dict[str, st.ComponentState] = {}
            for component in feature.plan.components:
                state = self.store.component(target.name, slug, component.name)
                comp_key = f"comp:{target.name}/{slug}/{component.name}"
                if state.state != st.MERGED and comp_key not in active_locks \
                        and self.promoted(feature, component.name):
                    self.sides(target)[0].delete(target.work_branch(slug, component.name))
                    state.state, state.note = st.MERGED, "merged on GitHub"
                    self.store.save(state)
                states[component.name] = state
                if state.state == st.MERGED:
                    merged.add(component.name)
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
                locks = {land_key, f"fgate:{target.name}/{slug}"}
                if not has_comp and eligible(land_key, locks):
                    tasks.append((land_key, locks,
                                  lambda r=req, t=target_name, s=slug: self._land_task(r, t, s)))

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

    def _run_concurrent(self, until_idle: bool, interval: int, max_steps: int | None) -> None:
        self.recover()
        steps = failures = 0
        last = None
        in_flight: dict[Future, tuple[str, set[str]]] = {}
        active_locks: set[str] = set()
        no_progress: dict[str, float] = {}
        with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
            while (max_steps is None or steps < max_steps) or in_flight:
                try:
                    self.flush()
                    if (max_steps is None or steps + len(in_flight) < max_steps) \
                            and self.discover():
                        no_progress.clear()
                        steps += 1
                        self.flush()
                        failures, last = 0, None
                        continue
                    now = time.monotonic()
                    if not until_idle:
                        expired = [k for k, ts in no_progress.items() if (now - ts) >= interval]
                        for k in expired:
                            no_progress.pop(k, None)
                    if max_steps is None or steps + len(in_flight) < max_steps:
                        self.refresh()
                        for work_key, locks, fn in self._concurrent_tasks(
                                active_locks, no_progress, interval, until_idle):
                            if len(in_flight) >= self.concurrency:
                                break
                            if max_steps is not None and steps + len(in_flight) >= max_steps:
                                break
                            if locks & active_locks:
                                continue
                            active_locks |= locks
                            in_flight[pool.submit(fn)] = (work_key, locks)
                except Exception as err:
                    if self.strict or until_idle:
                        raise
                    failures += 1
                    detail = f"{type(err).__name__}: {err}"[:600]
                    if detail != last:
                        self.store.incident("unreachable" if transient(err) else "error", detail)
                        self._log(f"{time.strftime('%H:%M:%S')} {detail}; waiting")
                    last = detail
                    time.sleep(min(interval * failures, 900))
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
                            moved = fut.result()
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
                            no_progress[work_key] = time.monotonic()
                            time.sleep(min(interval * failures, 900))
                        else:
                            failures, last = 0, None
                            if moved:
                                no_progress.clear()
                                steps += 1
                            else:
                                no_progress[work_key] = time.monotonic()
                    self.flush()
                    continue

                if until_idle:
                    return
                if max_steps is not None and steps >= max_steps:
                    return
                self.store.set_mark("daemon:alive", str(int(time.time())))
                no_progress.clear()
                time.sleep(interval)

    def run(self, until_idle: bool = False, interval: int = 60, max_steps: int | None = None
            ) -> None:
        if self.concurrency > 1:
            self._run_concurrent(until_idle, interval, max_steps)
            return
        self.recover()
        steps = failures = 0
        last = None
        while max_steps is None or steps < max_steps:
            try:
                moved = self.step()
            except Exception as err:
                if self.strict or until_idle:
                    raise
                # GitHub or the network is away, or a step outside any one request
                # failed. Nothing is lost: wait, longer each time, and go on.
                failures += 1
                detail = f"{type(err).__name__}: {err}"[:600]
                if detail != last:
                    self.store.incident("unreachable" if transient(err) else "error", detail)
                    self._log(f"{time.strftime('%H:%M:%S')} {detail}; waiting")
                last = detail
                time.sleep(min(interval * failures, 900))
                continue
            failures, last = 0, None
            if moved:
                steps += 1
                continue
            if until_idle:
                return
            self.store.set_mark("daemon:alive", str(int(time.time())))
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
        attempt = state.attempts + 1
        on_credit = self.credit_build_ready(
            feature.plan.component_class(state.component, feature.contract), attempt)
        if not on_credit and self.store.parked("claude"):
            return False
        if attempt > self.config.max_attempts:
            self.decide(feature, state, "exhausted",
                        f"{self.config.max_attempts} attempts did not pass the gate. The last "
                        f"refusal:\n\n{state.feedback or state.note or ''}")
            return True
        workshop, hub = self.sides(feature.target)
        repo, contract, plan = workshop.repo, feature.contract, feature.plan
        component = plan.component(state.component)
        klass = plan.component_class(component.name, contract)
        route = self.config.routes["build.credit" if on_credit else f"build.{klass}"]
        model = route.model(1 if on_credit else attempt)

        start, restart_note = self.start_tree(feature, state)
        feedback = "\n\n".join(x for x in (restart_note, state.feedback) if x) or None
        request = hub.issue_text(plan.request) if plan.request else None
        prompt = builder_prompt(contract, plan, component.name, feature.brief, request, feedback)
        image = self._images(repo, contract, feature.tip)
        mounts = self.data_mounts(feature.target, contract)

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
        self.say(f"build attempt {attempt} with {model} ({klass})"
                 + (" on the API credit" if on_credit else ""), state)
        try:
            result = self.agents.build(
                image=image, worktree=worktree, model=model, prompt=prompt,
                system_file=system_file, env=env, cpus=contract.environment.cpus,
                memory_gb=contract.environment.memory_gb + 2, log=log,
                **({"data": mounts} if mounts else {}),
                **({"credit": True} if on_credit else {}))
            if on_credit:
                self._finish(run_id, result)
                if result.failure in ("usage_limit", "credit"):
                    self.park_credit(result.summary or "the API credit is spent")
                    self.keep_partial(feature, state, worktree, start)
                    return True
                return self.after_build(feature, state, attempt, result, worktree, start)
            if self.config.measure_quota and result.failure != "usage_limit" \
                    and result.quota_after is None:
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
            self.keep_partial(feature, state, worktree, start)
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

    def keep_partial(self, feature: Feature, state: st.ComponentState, worktree: Path,
                     start: str) -> None:
        """Keep what a builder had written when its usage window closed, so the next
        session continues from it (design section 2.6.2). The commit stays in the
        daemon's own clone; nothing is pushed."""
        workshop, _hub = self.sides(feature.target)
        repo = workshop.repo
        component = feature.plan.component(state.component)
        remove_placeholders(
            worktree, set(repo.files(start)),
            lambda p: feature.contract.is_test(p) or matches_any(p, component.paths))
        tree = workshop.snapshot(worktree, start)
        if tree == start:
            return
        commit = workshop.commit(tree, feature.tip, f"{state.slug}: {state.component} "
                                 "(unfinished: the usage window closed)\n")
        if self.scanner.scan_commit(repo, feature.tip, commit):
            return
        state.head = commit
        note = ("The previous session was cut off when the usage window closed. What it had "
                "written is in the working tree. Check it, then finish the component.")
        if note not in (state.feedback or ""):
            state.feedback = "\n\n".join(x for x in (state.feedback, note) if x)
        state.note = "unfinished work kept for the next session"
        self.store.save(state)
        self.say(state.note, state)

    # -- gate --------------------------------------------------------------------------
    def merged(self, feature: Feature, state: st.ComponentState, how: str = "") -> bool:
        workshop, _hub = self.sides(feature.target)
        # The branch goes first: stopped between the two, the daemon comes back here.
        workshop.delete(feature.target.work_branch(state.slug, state.component))
        state.state, state.note = st.MERGED, f"merged as #{state.pr}{how}"
        self.store.save(state)
        self.say(f"merged (#{state.pr}) after {state.attempts} attempt(s){how}", state)
        return True

    def gate_step(self, feature: Feature, state: st.ComponentState) -> bool:
        workshop, hub = self.sides(feature.target)
        # Look before asking: the gate may have merged it just before the daemon stopped.
        pull = hub.pull(state.pr) if state.pr else None
        if pull and pull["merged"]:
            return self.merged(feature, state)
        if pull and pull["state"] != "open":
            state.state, state.pr, state.note = st.READY, None, "its pull request was closed"
            self.store.save(state)
            self.say("the pull request was closed without merging; back to the builder", state)
            return True
        verdict = self._gate(feature.target, state.pr)
        outcome = verdict.get("state")
        reasons = [str(r) for r in verdict.get("reasons") or []]
        if outcome == "green":
            if not verdict.get("merged"):
                state.note = "green; GitHub has not merged it yet"
                self.store.save(state)
                return False
            return self.merged(feature, state)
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

        tails = [self.check_output(state, c) for c in verdict.get("checks") or []
                 if not c.get("passed") and c.get("tail")]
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

    def check_output(self, state: st.ComponentState, check: dict) -> str:
        """What a failed check printed, for the builder's next attempt. Long output is
        condensed first by a small model on the API credit, or failing that by a small
        Gemini model; the end of the raw output is always kept (design section 2.6.4)."""
        raw = f"Output of `{check['id']}`:\n\n```\n{check['tail']}\n```"
        full = check["tail"]
        path = check.get("log")
        if path and Path(path).is_file():
            with Path(path).open("rb") as handle:
                handle.seek(max(0, Path(path).stat().st_size - CONDENSE_MAX_BYTES))
                full = handle.read().decode("utf-8", "replace")
        if len(full.encode()) <= CONDENSE_FROM_BYTES or not self.config.condense_logs:
            return raw
        short = self.condense(state, check["id"], full)
        if not short:
            return raw
        return (f"What `{check['id']}` reported, condensed from {len(full.encode())} bytes of "
                f"output:\n\n{short}\n\nThe end of the raw output:\n\n```\n"
                f"{check['tail'][-1500:]}\n```")

    def condense(self, state: st.ComponentState, check_id: str, output: str) -> str | None:
        prompt = condense_prompt(check_id, output)
        result = None
        if self.credit_ready():
            result = self.run_claude(state.target, state.slug, state.component, "condense",
                                     prompt=prompt, schema=CONDENSE_SCHEMA)
        if (result is None or not result.ok) and "condense.fallback" in self.config.routes:
            scratch = Path(tempfile.mkdtemp(prefix="factory-condense-"))
            try:
                result = self.run_agy(state.target, state.slug, state.component,
                                      "condense.fallback", prompt=prompt,
                                      schema=CONDENSE_SCHEMA, worktree=scratch,
                                      image=PROXY_IMAGE)
            finally:
                self.discard(scratch)
        if result is None or not result.ok:
            return None
        short = str(result.detail.get("summary", "")).strip()[:3000]
        return None if not short or self.scanner.scan(short, "a condensed log") else short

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
    def review_route(self, feature: Feature) -> tuple[str | None, dict | None]:
        """Which route reviews now: `review`, the fallback on the API credit, or None to
        wait. Also the Google usage windows, when they were read.

        The reviewer is a Gemini model, so that it is not from the builder's vendor.
        When Google's window is used up, a Claude model on the API credit reviews
        instead and the result is marked as a same-vendor review, unless the repository
        asks for `strict_cross_vendor`, in which case the review waits."""
        parked = self.store.parked("agy")
        before = None
        if not parked:
            ready, before = self.agy_ready()
            if ready:
                return "review", before
            parked = self.store.parked("agy")
        wait = (parked[0] - time.time()) if parked else 0
        if feature.contract.strict_cross_vendor or not self.config.review_fallback \
                or wait < self.config.fallback_after_minutes * 60 or not self.credit_ready():
            return None, before
        return "review.fallback", before

    def review_step(self, feature: Feature, state: st.ComponentState) -> bool:
        workshop, hub = self.sides(feature.target)
        repo, plan = workshop.repo, feature.plan
        # A result already posted on this commit stands: the daemon stopped after posting
        # it and before saving that it had.
        posted = hub.review_on(state.pr, state.head)
        if posted is not None:
            state.blocks += REVIEW_BLOCK in posted
            state.state, state.note = st.GATE, "the reviewer's result was already posted"
            self.store.save(state)
            return True
        stage, before = self.review_route(feature)
        if stage is None:
            return False  # parked: wait for Google's window

        route = self.config.routes[stage]
        credit = route.harness == "claude-api"
        model = route.model(1)
        entries = repo.diff(feature.tip, state.head)
        changed = {entry.path for entry in entries}
        diff = repo.run("diff", "-U20", "--no-color", "--no-ext-diff", "--no-textconv",
                        "--no-renames", feature.tip, state.head).stdout.decode("utf-8", "replace")
        acceptance = {row.final: (repo.read(feature.tip, row.staged) or b"").decode(
            "utf-8", "replace") for row in plan.promoted_by(state.component)}
        report = feature.contract.report
        prompt = reviewer_prompt(
            plan, state.component, feature.brief, acceptance,
            diff if len(diff.encode()) <= INLINE_DIFF_BYTES else None,
            report_output=report.output if plan.kind == "analysis" and report is not None
            and holds_output(plan.component(state.component).paths, report.output) else None)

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
            if credit:
                self.say(f"review with {model} on the API credit (same vendor as the "
                         "builder): Google's window is used up", state)
                result = self.agents.review_credit(
                    tree=tree_dir, review_dir=review_dir, model=model, prompt=prompt,
                    changed=changed, log=log)
            else:
                self.say(f"review with {model}", state)
                result = self.agents.review(tree=tree_dir, review_dir=review_dir, model=model,
                                            prompt=prompt, changed=changed, log=log)
                result.quota_before = before
                if result.failure == "usage_limit":
                    with self._agy_quota_lock:
                        self._agy_quota_cache = None
                elif self.config.measure_quota:
                    result.quota_after = self._cached_agy_quota(fresh=True)
            self._finish(run_id, result)
        finally:
            self.discard(scratch)

        if credit and result.failure in ("usage_limit", "credit"):
            self.park_credit(result.summary or "the API credit is spent")
            return True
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
        who = f"Reviewed by {model}. A reviewer can block and cannot approve."
        if credit:
            who = (f"**Same-vendor review.** Reviewed by {model} on the API credit, because "
                   "Google's usage window is used up. The builder was also a Claude model, so "
                   "this review is weaker than the usual one. A reviewer can block and cannot "
                   f"approve.\n\n{REVIEW_SAME_VENDOR}")
        if findings:
            body = ("**Reviewer: blocked.** " + result.detail.get("summary", "") + "\n\n"
                    + "\n".join(lines) + f"\n\n{who}\n\n{REVIEW_BLOCK}")
        else:
            body = ("**Reviewer: no blocking finding.** " + result.detail.get("summary", "")
                    + f"\n\n{who}\n\n" + REVIEW_PASS)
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
    sandbox = Sandbox()
    return Daemon(
        config, st.Store(state / "factory.db"),
        Agents(sandbox, secrets.get("CLAUDE_CODE_OAUTH_TOKEN"),
               api_key=secrets.get("ANTHROPIC_API_KEY")),
        scanner=Scanner(secrets), state_root=state, log=log,
        housekeeping=lambda: sandbox.clear_session(session, scratch) + sandbox.reset_proxies(),
        hubs=lambda target: Hub(target, Client(target.repo, app.token)),
        workshops=lambda target: Workshop(
            target, state / session / f"{target.repo.replace('/', '--')}.git", app.token,
            identity=identity),
        concurrency=config.concurrency, fetch_interval=15.0)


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
