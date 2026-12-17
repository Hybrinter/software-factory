"""Phase 1 exit test, on GitHub (design section 3).

    GH_OWNER_TOKEN=... uv run python ops/phase1/exit_test.py --repo Hybrinter/software-factory

Drives real pull requests through the gate on the sandbox branches. The agent App
opens them, as the daemon will; the owner's token is used only to approve the
briefs and the first contract, which are the owner's decisions in the design.
Every pull request it opens is closed again, except the two briefs and the one
good component, which the gate merges into throwaway feature branches. Nothing
lands on the sandbox trunk except the package itself, the first time.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import scenario as sc  # noqa: E402
from workspace import Workspace  # noqa: E402

from factory.config import repo_config  # noqa: E402
from factory.doctor import audit  # noqa: E402
from factory.git import Repo  # noqa: E402
from factory.github import App, Client  # noqa: E402
from factory.runner import PodmanRunner  # noqa: E402
from factory.service import CHECK_NAME, GateService  # noqa: E402

CONCLUSION = {"green": "success", "failed": "failure", "review": "action_required",
              "pending": None}


class Live:
    def __init__(self, target: str) -> None:
        self.config = repo_config(target)
        repo = self.config.repo
        # Phase 1 has no reviewer, so the fifth auto-merge condition is off here.
        self.service = GateService(self.config, require_review=False)
        self.agent_app = App("agent")
        self.agent = Client(repo, self.agent_app.token)
        self.owner = Client(repo, os.environ["GH_OWNER_TOKEN"])
        self.work = Workspace(Path(tempfile.mkdtemp(prefix="factory-p1-")),
                              remote=f"https://github.com/{repo}.git")
        self.stamp = time.strftime("%m%d-%H%M%S")
        self.results: list[tuple[bool, str, str, str]] = []
        self.branches: set[str] = set()

    # -- helpers ---------------------------------------------------------------
    def note(self, ok: bool, name: str, got: str, detail: str = "") -> bool:
        self.results.append((ok, name, got, detail))
        print(f"[{'ok  ' if ok else 'FAIL'}] {name:34} {got:9} {detail[:120]}", flush=True)
        return ok

    def tip(self, branch: str) -> str:
        self.work.git("fetch", "-q", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
        return self.work.git("rev-parse", f"origin/{branch}")

    def push(self, sha: str, branch: str) -> None:
        self.work.push(self.agent_app.token(), sha, branch, force=True)
        self.branches.add(branch)

    def open_pr(self, head: str, base: str, title: str) -> int:
        status, data = self.agent.request("POST", "/pulls", {
            "head": head, "base": base, "title": f"[phase 1 test] {title}",
            "body": "Opened by the phase 1 exit test (`ops/phase1/exit_test.py`). "
                    "Safe to ignore."})
        if status != 201:
            raise RuntimeError(f"could not open a PR from {head}: {data}")
        time.sleep(1)
        return data["number"]

    def close_pr(self, number: int) -> None:
        self.agent.request("PATCH", f"/pulls/{number}", {"state": "closed"})

    def approve(self, number: int) -> None:
        status, data = self.owner.request("POST", f"/pulls/{number}/reviews",
                                          {"event": "APPROVE"})
        if status != 200:
            raise RuntimeError(f"owner approval failed: {data}")

    def reported(self, sha: str) -> str | None:
        """The conclusion GitHub shows for the gate's latest check on a commit."""
        runs = [r for r in self.agent.pages(f"/commits/{sha}/check-runs")
                if r["name"] == CHECK_NAME]
        runs.sort(key=lambda r: r["id"])
        return runs[-1]["conclusion"] if runs else "missing"

    def judge(self, number: int, name: str, expect: str, reason: str = "",
              merge: bool = False) -> bool:
        """Run the gate on a pull request and compare with what is required."""
        _target, verdict = self.service.handle(number, merge=merge)
        pull = self.agent.pull(number)
        got = verdict.state.value if verdict else "skipped"
        shown = self.reported(pull["head"]["sha"])
        ok = (got == expect and shown == CONCLUSION[expect]
              and (not reason or any(reason in r for r in verdict.reasons)))
        detail = (verdict.reasons or [""])[0] if verdict else ""
        return self.note(ok, f"#{number} {name}", got, detail)

    def approved_then_merged(self, number: int, name: str) -> bool:
        """A pull request that needs the owner: review, approve, green, merged."""
        ok = self.judge(number, f"{name} (before approval)", "review", merge=True)
        self.approve(number)
        ok &= self.judge(number, f"{name} (approved)", "green", merge=True)
        merged = self.agent.pull(number)["merged"]
        return ok & self.note(merged, f"#{number} {name} merged by the gate", str(merged))

    # -- stages ------------------------------------------------------------------
    def bootstrap(self) -> None:
        """Put the sandbox package on the trunk if it is not there yet."""
        trunk = self.tip(self.config.trunk)
        current = {p: Repo(self.work.path).read(trunk, p) for p in sc.quadlab_files()}
        if all(current[p] == text.encode() for p, text in sc.quadlab_files().items()):
            self.note(True, "sandbox package on the trunk", "present")
            return
        head = self.work.commit(trunk, sc.quadlab_files(), "Add the quadlab sandbox package")
        branch = f"{self.config.work_prefix}init-{self.stamp}"
        self.push(head, branch)
        number = self.open_pr(branch, self.config.trunk, "sandbox package and contract")
        self.approved_then_merged(number, "first contract")

    def doctor(self) -> None:
        self.service.fetch()
        mirror = self.service.mirror

        def runner(repo):
            return lambda contract, trusted: PodmanRunner(repo, contract, trusted)

        report = audit(mirror, f"refs/heads/{self.config.trunk}", runner(mirror))
        self.note(report.healthy, "doctor: trunk is healthy", "healthy" if report.healthy
                  else "flagged", ", ".join(report.flagged))
        trunk = self.tip(self.config.trunk)
        hollow = sc.quadlab_files()[".factory/repo.yaml"].replace(
            "protected:", sc.HOLLOW_CHECK + "protected:")
        local = Repo(self.work.path)
        commit = self.work.commit(trunk, {".factory/repo.yaml": hollow}, "hollow check")
        flagged = audit(local, commit, runner(local)).flagged
        self.note(flagged == ["smoke"], "doctor: flags a hollow check", ",".join(flagged) or "none",
                  "a check that passes with its covered paths deleted")

    def feature(self, slug: str, component: str, rows: dict) -> str:
        """Create a feature branch and merge its approved brief. Returns the branch."""
        branch = self.config.feature_branch(slug)
        self.work.push(self.agent_app.token(), self.tip(self.config.trunk), branch)
        brief = self.work.commit(self.tip(branch), sc.brief_files(slug, component, rows),
                                 f"Brief for {slug}")
        head = self.config.work_branch(slug, "brief")
        self.push(brief, head)
        self.approved_then_merged(self.open_pr(head, branch, f"brief: {slug}"), f"brief {slug}")
        return branch

    def case(self, slug: str, component: str, base_sha: str, good: dict, case: sc.Case) -> None:
        extra = {k.format(slug=slug): v for k, v in case.extra.items()}
        head = self.work.commit(base_sha, {**good, **extra}, f"{component}: {case.name}")
        branch = self.config.work_branch(slug, component)
        self.push(head, branch)
        kind = "allowed" if case.expect == "green" else "tamper"
        number = self.open_pr(branch, self.config.feature_branch(slug), f"{kind}: {case.name}")
        self.judge(number, case.name, case.expect, case.reason)
        self.close_pr(number)

    def run(self) -> int:
        self.bootstrap()
        self.doctor()

        slug = f"simpson-{self.stamp}"
        branch = self.feature(slug, "simpson", sc.SIMPSON_ROWS)
        base = self.tip(branch)
        for case in sc.ALLOWED + sc.TAMPERS:
            self.case(slug, "simpson", base, sc.GOOD, case)

        weak = f"weak-{self.stamp}"
        weak_branch = self.feature(weak, "noop", sc.WEAK_ROWS)
        self.case(weak, "noop", self.tip(weak_branch), sc.WEAK_GOOD, sc.WEAK_CASE)

        # The gate merges a good component with no human action.
        work = self.config.work_branch(slug, "simpson")
        good = self.work.commit(base, sc.GOOD, "simpson: good")
        self.push(good, work)
        number = self.open_pr(work, branch, "the good component, merged by the gate")
        self.judge(number, "good component", "green", merge=True)
        merged = self.agent.pull(number)["merged"]
        self.note(merged, f"#{number} merged with no approval", str(merged))

        # A pull request left behind by that merge is held as pending, not failed.
        stale = self.work.commit(base, {**sc.GOOD, **sc.ALLOWED[2].extra}, "simpson: stale")
        self.push(stale, work)
        number = self.open_pr(work, branch, "behind the feature branch")
        self.judge(number, "behind", "pending")
        self.close_pr(number)

        # The finished feature: green, and left for the owner. The gate does not land it.
        number = self.open_pr(branch, self.config.trunk, f"acceptance: {slug}")
        self.judge(number, "acceptance", "green", merge=True)
        still_open = self.agent.pull(number)["state"] == "open"
        self.note(still_open, f"#{number} waits for the owner", "open" if still_open else "merged")
        self.close_pr(number)

        for name in sorted(self.branches):
            self.work.git("push", "-q", "origin", f":refs/heads/{name}",
                          token=self.agent_app.token(), check=False)

        failed = [r for r in self.results if not r[0]]
        tampers = len(sc.TAMPERS) + 1
        print(f"\n{len(self.results) - len(failed)}/{len(self.results)} steps as required "
              f"({len(sc.ALLOWED)} allowed changes, {tampers} tampers); feature branches "
              f"{branch} and {weak_branch}")
        return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", default="quadlab")
    args = parser.parse_args()
    if not os.environ.get("GH_OWNER_TOKEN"):
        sys.exit("GH_OWNER_TOKEN is not set")
    return Live(args.target).run()


if __name__ == "__main__":
    sys.exit(main())
