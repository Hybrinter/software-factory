"""A dry run of the phase 2 scenario with no model and no GitHub.

    uv run python ops/phase2/local_test.py

The real daemon and the real gate rule run against a local repository, with the
repository's checks in real containers. Only two things are stand-ins: the builder
writes the reference solution, and the reviewer always passes. It proves that every
hand-written plan can be satisfied, that each acceptance check is red before its
component and green after, and that the ten components merge in dependency order.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import scenario as sc  # noqa: E402

from factory import store as st  # noqa: E402
from factory.agents import AgentResult  # noqa: E402
from factory.config import DEFAULT_ROUTES, Config, RepoConfig  # noqa: E402
from factory.credentials import Scanner  # noqa: E402
from factory.daemon import Daemon, Workshop  # noqa: E402
from factory.gate import State, evaluate_component  # noqa: E402
from factory.git import Repo  # noqa: E402
from factory.runner import PodmanRunner  # noqa: E402
from factory.service import REVIEW_PASS  # noqa: E402


class LocalRemote:
    """A plain repository that plays GitHub: branches, and a gate that merges."""

    def __init__(self, path: Path) -> None:
        self.path, self.repo = path, Repo(path)
        path.mkdir(parents=True)
        self.git("init", "-q", "-b", "scratch")
        self.git("config", "user.name", "phase2-local")
        self.git("config", "user.email", "phase2-local@example.invalid")
        self.git("config", "core.autocrlf", "false")

    def git(self, *args: str) -> str:
        done = subprocess.run(["git", *args], cwd=self.path, capture_output=True, text=True,
                              env=dict(os.environ, GIT_CONFIG_NOSYSTEM="1"))
        if done.returncode != 0:
            raise RuntimeError(f"git {args[0]}: {done.stderr.strip()}")
        return done.stdout.strip()

    def commit(self, branch: str, parent: str | None, files: dict[str, str]) -> str:
        if parent:
            self.git("checkout", "-q", "-B", branch, parent)
        else:
            self.git("checkout", "-q", "--orphan", branch)
        for name, content in files.items():
            target = self.path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, newline="\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", branch)
        sha = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "--detach")
        return sha


class Hub:
    def __init__(self) -> None:
        self.pulls: dict[int, tuple[str, str]] = {}
        self.reviews: dict[tuple[int, str], str] = {}
        self.decisions: list[str] = []

    def ensure_pr(self, head, base, title, body):
        for number, pair in self.pulls.items():
            if pair == (head, base):
                return number
        self.pulls[len(self.pulls) + 1] = (head, base)
        return len(self.pulls)

    def post_review(self, number, sha, body):
        self.reviews[(number, sha)] = body

    def comment(self, number, body):
        self.decisions.append(body)

    def label(self, number, label):
        pass

    def issue_text(self, number):
        return None


class ReferenceAgents:
    """A builder that writes the reference solution, and a reviewer that passes."""

    def __init__(self, feature: sc.Feature, store: st.Store, target: str, slug: str) -> None:
        self.feature, self.store, self.target, self.slug = feature, store, target, slug
        self.building: str | None = None

    def build(self, *, worktree: Path, model: str, prompt: str, **_):
        part = next(p for p in self.feature.parts if f"Name: `{p.name}`" in prompt)
        merged = [c.component for c in self.store.components(self.target, self.slug)
                  if c.state == st.MERGED]
        for name, content in self.feature.reference(part, merged).items():
            target = worktree / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, newline="\n")
        return AgentResult("claude", model, ok=True, outcome="done",
                           summary=f"Reference solution for {part.name}.")

    def review(self, *, model: str, **_):
        return AgentResult("agy", model, ok=True, outcome="pass",
                           detail={"findings": [], "summary": "Stand-in reviewer."})

    def claude_quota(self):
        return None

    def agy_quota(self):
        return None


def run_feature(feature: sc.Feature, root: Path) -> bool:
    slug = f"{feature.name}-local"
    target = RepoConfig(feature.target, "local/local", "trunk", "feature/", "work/", ("owner",))
    remote = LocalRemote(root / "remote")
    trunk = remote.commit("trunk", None, sc.package_files(feature.target))
    remote.commit(f"feature/{slug}", trunk, feature.brief_files(slug))
    store, hub = st.Store(":memory:"), Hub()
    store.add_feature(target.name, slug)
    records: list[tuple[str, list]] = []

    def gate(_target, number) -> dict:
        head_ref, base_ref = hub.pulls[number]
        head, base = remote.repo.commit(f"refs/heads/{head_ref}"), remote.repo.commit(
            f"refs/heads/{base_ref}")
        component = head_ref.rsplit("/", 1)[1]
        review = hub.reviews.get((number, head))
        verdict = evaluate_component(
            remote.repo, base, head, slug, component,
            lambda contract, trusted: PodmanRunner(remote.repo, contract, trusted),
            review_lookup=lambda: (REVIEW_PASS in review, review) if review else None)
        merged = None
        if verdict.state is State.GREEN:
            remote.git("update-ref", f"refs/heads/{base_ref}", head)
            merged = True
            records.append((component, [(r.row, r.before) for r in verdict.rows]))
        return {"state": verdict.state.value, "waiting": verdict.waiting, "merged": merged,
                "reasons": verdict.reasons, "review_reasons": verdict.review_reasons,
                "checks": [{"id": o.check_id, "passed": o.passed, "tail": o.tail}
                           for o in verdict.outcomes]}

    daemon = Daemon(
        Config({target.name: target}, dict(DEFAULT_ROUTES), measure_quota=False), store,
        ReferenceAgents(feature, store, target.name, slug), scanner=Scanner({}),
        state_root=root / "state", hubs=lambda _t: hub, gate=gate,
        workshops=lambda t: Workshop(t, root / "mirror.git", remote=str(remote.path)),
        images=lambda repo, contract, trusted: "unused")
    daemon.run(until_idle=True, max_steps=60)

    ok = True
    for part in feature.parts:
        state = store.component(target.name, slug, part.name)
        rows = dict(records).get(part.name, [])
        red = all(before == "red" for _row, before in rows) and bool(rows)
        good = state.state == st.MERGED and state.attempts == 1 and red
        ok &= good
        print(f"[{'ok  ' if good else 'FAIL'}] {feature.target}/{part.name:9} {state.state:8} "
              f"attempts {state.attempts}  rows {', '.join(f'{r}: {b}' for r, b in rows)}"
              f"  {'' if good else state.note or ''}")
        if not good and state.feedback:
            print(state.feedback[:3000])
    for text in hub.decisions:
        print(text[:3000])
    return ok


def main() -> int:
    ok = True
    for feature in sc.FEATURES.values():
        with tempfile.TemporaryDirectory(prefix="factory-p2-") as tmp:
            ok &= run_feature(feature, Path(tmp))
    print("\nevery plan is satisfiable and every check was red before its component"
          if ok else "\nFAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
