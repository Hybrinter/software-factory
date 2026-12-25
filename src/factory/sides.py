"""The daemon's two sides: its own clone of a repository (`Workshop`) and that
repository on GitHub (`Hub`), both as the agent App."""

from __future__ import annotations

import base64
import os
import subprocess
import tempfile
import threading
import urllib.error
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from factory.config import RepoConfig
from factory.contract import Contract
from factory.git import GitError, Repo
from factory.github import Client, call
from factory.intake import DRAFT_LABEL, REQUEST_LABEL
from factory.plan import Plan
from factory.service import REVIEW_BLOCK, REVIEW_PASS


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

    def publish_page(self, number: int, name: str, html: str, sha: str) -> str | None:
        """Put an HTML page on a pull request's Artifacts tab, for the commit it is about, or
        a new version of the one there by that name. What GitHub had against it, or None."""
        status, data = self.client.request(
            "PUT", f"/pulls/{number}/artifacts/{urllib.parse.quote(name)}",
            {"type": "embedded_html", "body": html, "commit_oid": sha})
        if status in (200, 201):
            return None
        return f"{status} {data.get('message', '') if isinstance(data, dict) else data}"[:300]

    def pull(self, number: int) -> dict | None:
        """Where a pull request stands, or None if GitHub could not say."""
        status, data = self.client.request("GET", f"/pulls/{number}")
        if status != 200:
            return None
        return {"state": data["state"], "merged": bool(data.get("merged")),
                "head": data["head"]["sha"], "body": data.get("body") or ""}

    def approved(self, number: int, sha: str, owners) -> str | None:
        """When an owner approved exactly this commit, if their latest review does."""
        names = {owner.lower() for owner in owners}
        return max((at for login, at in self.client.approving_logins(number, sha).items()
                    if login.lower() in names), default=None)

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

    def undrafted_by(self, number: int) -> str | None:
        """Who last took the draft label off an issue, or None if nobody did. Agents can
        change labels too, so that the label is gone does not say that an owner did it."""
        last = None
        for event in self.client.pages(f"/issues/{number}/events"):  # oldest first
            if event.get("event") == "unlabeled" \
                    and (event.get("label") or {}).get("name", "").lower() == DRAFT_LABEL:
                last = (event.get("actor") or {}).get("login", "")
        return last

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
