"""Phase 0 exit test: does GitHub enforce what the design relies on?

Run inside WSL with the owner's token in GH_OWNER_TOKEN:
    python3 ops/phase0/enforcement_test.py --owner Hybrinter --repo software-factory

It acts as three identities: the agent App (what the daemon pushes with), the gate
App, and the owner. Each step states whether GitHub must refuse it or allow it
(design.md section 3, phase 0). The CLI-after-reboot line of the exit test is
separate. Exit code 0 means every step behaved as required.

Each run uses a fresh `sandbox/feature/p0-<stamp>` branch. That branch cannot be
deleted afterwards: the ruleset forbids it, which is one of the things tested.
"""

from __future__ import annotations

import argparse
import base64
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from ghapp import App, call

CHECK = "factory/gate"
REFUSE, ALLOW, SETUP = "refuse", "allow", "setup"


@dataclass
class Result:
    name: str
    expect: str
    ok: bool
    detail: str


class Run:
    def __init__(self, owner: str, repo: str) -> None:
        self.owner, self.repo = owner, repo
        self.api = f"/repos/{owner}/{repo}"
        self.url = f"https://github.com/{owner}/{repo}"
        self.tokens = {
            "agent": App("agent").token(),
            "gate": App("gate").token(),
            "owner": os.environ["GH_OWNER_TOKEN"],
        }
        self.results: list[Result] = []
        self.work = Path(tempfile.mkdtemp(prefix="factory-p0-"))
        self.stamp = time.strftime("%m%d-%H%M%S")
        self.feature = f"sandbox/feature/p0-{self.stamp}"

    # -- recording ---------------------------------------------------------
    def record(self, name: str, expect: str, happened: bool, detail: str) -> bool:
        """`happened` is whether GitHub let the action through."""
        ok = happened if expect in (ALLOW, SETUP) else not happened
        self.results.append(Result(name, expect, ok, " ".join(str(detail).split())[:230]))
        mark = "ok  " if ok else "FAIL"
        print(f"[{mark}] {expect:6} {name}", flush=True)
        if expect == SETUP and not ok:
            self.finish()
        return ok

    def finish(self) -> None:
        print()
        width = max(len(r.name) for r in self.results)
        for r in self.results:
            verdict = "pass" if r.ok else "FAIL"
            print(f"{verdict}  {r.expect:6}  {r.name:{width}}  {r.detail}")
        tested = [r for r in self.results if r.expect != SETUP]
        failed = [r for r in self.results if not r.ok]
        print(f"\n{len(tested) - len([f for f in failed if f.expect != SETUP])}/{len(tested)} "
              f"enforcement steps behaved as required; feature branch {self.feature}")
        sys.exit(1 if failed else 0)

    # -- git ---------------------------------------------------------------
    def git(self, *args: str, who: str | None = None) -> subprocess.CompletedProcess:
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        if who:
            basic = base64.b64encode(f"x-access-token:{self.tokens[who]}".encode()).decode()
            env.update(
                GIT_CONFIG_COUNT="2",
                GIT_CONFIG_KEY_0="http.https://github.com/.extraheader",
                GIT_CONFIG_VALUE_0=f"AUTHORIZATION: basic {basic}",
                GIT_CONFIG_KEY_1="credential.helper",
                GIT_CONFIG_VALUE_1="",
            )
        return subprocess.run(
            ["git", *args], cwd=self.work, env=env, capture_output=True, text=True
        )

    def commit_on(self, base: str, path: str, text: str, message: str) -> str:
        """Create a commit adding one file on top of `base`; returns its sha."""
        self.git("checkout", "-q", "--detach", base)
        target = self.work / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        self.git("add", "-A")
        done = self.git("commit", "-q", "-m", message)
        if done.returncode:
            raise RuntimeError(done.stderr)
        return self.git("rev-parse", "HEAD").stdout.strip()

    def push(self, who: str, src: str, branch: str, force: bool = False):
        args = ["push", "--porcelain", *(["--force"] if force else []), "origin",
                f"{src}:refs/heads/{branch}"]
        done = self.git(*args, who=who)
        reason = [ln for ln in done.stderr.splitlines() if "remote:" in ln or "!" in ln]
        return done.returncode == 0, " | ".join(reason) or done.stdout

    # -- API ---------------------------------------------------------------
    def open_pr(self, who: str, head: str, base: str, title: str) -> dict:
        status, data = call("POST", f"{self.api}/pulls", token=self.tokens[who],
                            body={"head": head, "base": base, "title": title,
                                  "body": "Phase 0 enforcement test. Safe to ignore."})
        self.record(f"{who} opens PR {head} -> {base}", SETUP, status == 201,
                    f"#{data.get('number')}" if status == 201 else data)
        return data

    def settle(self, number: int) -> str:
        """Wait until GitHub has computed mergeability, so a refusal is a real one."""
        for _ in range(15):
            _, data = call("GET", f"{self.api}/pulls/{number}", token=self.tokens["gate"])
            if data.get("mergeable") is not None:
                return data.get("mergeable_state", "?")
            time.sleep(2)
        return "unknown"

    def merge(self, who: str, number: int) -> tuple[bool, str]:
        state = self.settle(number)
        status, data = call("PUT", f"{self.api}/pulls/{number}/merge", token=self.tokens[who],
                            body={"merge_method": "merge"})
        message = data.get("message", "") if isinstance(data, dict) else str(data)
        return status == 200, f"HTTP {status}, state {state}: {message}"

    def gate_check(self, sha: str) -> None:
        status, data = call("POST", f"{self.api}/check-runs", token=self.tokens["gate"],
                            body={"name": CHECK, "head_sha": sha, "status": "completed",
                                  "conclusion": "success",
                                  "output": {"title": "phase 0", "summary": "test"}})
        self.record(f"gate reports {CHECK} on {sha[:7]}", SETUP, status == 201,
                    f"HTTP {status}" if status == 201 else data)

    def review(self, who: str, number: int) -> tuple[bool, str]:
        status, data = call("POST", f"{self.api}/pulls/{number}/reviews",
                            token=self.tokens[who], body={"event": "APPROVE"})
        message = data.get("message", data.get("state", "")) if isinstance(data, dict) else data
        return status == 200, f"HTTP {status}: {message}"

    # -- the test ----------------------------------------------------------
    def run(self) -> None:
        clone = subprocess.run(
            ["git", "clone", "-q", "--branch", "sandbox/main", self.url, str(self.work)],
            capture_output=True, text=True)
        self.record("clone sandbox/main", SETUP, clone.returncode == 0, clone.stderr)
        self.git("config", "user.name", "factory-phase0")
        self.git("config", "user.email", "factory-phase0@users.noreply.github.com")
        trunk = self.git("rev-parse", "origin/sandbox/main").stdout.strip()
        feature, stamp = self.feature, self.stamp

        # 1. The daemon creates the feature branch.
        ok, why = self.push("agent", trunk, feature)
        self.record("agent App creates the feature branch", ALLOW, ok, why)
        if not ok:
            self.finish()

        # 2. Nobody pushes to it directly.
        direct = self.commit_on(trunk, f"p0/{stamp}-direct.txt", "direct\n", "direct push")
        for who in ("agent", "gate", "owner"):
            ok, why = self.push(who, direct, feature)
            self.record(f"{who} pushes a commit straight to the feature branch", REFUSE, ok, why)

        # 3. Nobody force-pushes or deletes it.
        self.git("checkout", "-q", "--orphan", f"orphan-{stamp}")
        self.git("commit", "-q", "--allow-empty", "-m", "unrelated history")
        orphan = self.git("rev-parse", "HEAD").stdout.strip()
        for who in ("agent", "gate", "owner"):
            ok, why = self.push(who, orphan, feature, force=True)
            self.record(f"{who} force-pushes the feature branch", REFUSE, ok, why)
        gone = self.git("push", "origin", f":refs/heads/{feature}", who="agent")
        self.record("agent deletes the feature branch", REFUSE, gone.returncode == 0,
                    " | ".join(ln for ln in gone.stderr.splitlines() if "remote:" in ln))

        # 4. An App without `workflows` cannot change a workflow file, on any branch.
        workflow = self.commit_on(trunk, ".github/workflows/p0.yml",
                                  "on: push\njobs: {}\n", "add a workflow")
        for who in ("agent", "gate"):
            branch = f"sandbox/work/p0-{stamp}-wf-{who}"
            ok, why = self.push(who, workflow, branch)
            self.record(f"{who} App pushes a workflow file", REFUSE, ok, why)
            if ok:
                self.git("push", "origin", f":refs/heads/{branch}", who="owner")

        # 5. A component PR into the feature branch.
        tip = self.git("ls-remote", "origin", f"refs/heads/{feature}").stdout.split()[0]
        component = self.commit_on(tip, f"p0/{stamp}.txt", "component\n", "phase 0 component")
        work = f"sandbox/work/p0-{stamp}-a"
        ok, why = self.push("agent", component, work)
        self.record("agent pushes a work branch", SETUP, ok, why)
        pr = self.open_pr("agent", work, feature, f"Phase 0 component {stamp}")
        number = pr["number"]

        # 6. It does not merge without the gate's check.
        for who in ("gate", "agent"):
            ok, why = self.merge(who, number)
            self.record(f"{who} App merges with no {CHECK} check", REFUSE, ok, why)

        # 7. Only the gate App can supply that check.
        status, data = call("POST", f"{self.api}/statuses/{component}", token=self.tokens["agent"],
                            body={"state": "success", "context": CHECK})
        self.record(f"agent App reports a {CHECK} status", REFUSE, status == 201,
                    f"HTTP {status}: {data.get('message', '')}")
        status, data = call("POST", f"{self.api}/check-runs", token=self.tokens["agent"],
                            body={"name": CHECK, "head_sha": component, "status": "completed",
                                  "conclusion": "success"})
        self.record(f"agent App reports a {CHECK} check run", REFUSE, status == 201,
                    f"HTTP {status}: {data.get('message', '')}")
        status, data = call("POST", f"{self.api}/statuses/{component}", token=self.tokens["owner"],
                            body={"state": "success", "context": CHECK})
        self.record(f"owner posts a look-alike {CHECK} status", SETUP, status == 201, f"HTTP {status}")
        ok, why = self.merge("gate", number)
        self.record(f"merge on a {CHECK} status from another source", REFUSE, ok, why)

        # 8. With the gate's own check, the gate merges with no approval.
        self.gate_check(component)
        ok, why = False, ""
        for _ in range(5):
            ok, why = self.merge("gate", number)
            if ok:
                break
            time.sleep(3)
        self.record("gate App merges a green PR with no approval", ALLOW, ok, why)
        self.git("push", "origin", f":refs/heads/{work}", who="agent")
        if not ok:
            self.finish()

        # 9. Landing on the trunk needs the owner.
        head = self.git("ls-remote", "origin", f"refs/heads/{feature}").stdout.split()[0]
        landing = self.open_pr("agent", feature, "sandbox/main", f"Phase 0 landing {stamp}")
        number = landing["number"]
        self.gate_check(head)
        ok, why = self.merge("gate", number)
        self.record("gate App merges into the trunk with no review", REFUSE, ok, why)
        ok, why = self.review("agent", number)
        self.record("agent App approves its own PR", REFUSE, ok, why)
        approved, why = self.review("gate", number)
        ok, merge_why = self.merge("gate", number)
        self.record("gate App's approval lets the trunk PR merge", REFUSE, ok,
                    f"review {why}; merge {merge_why}")
        ok, why = self.review("owner", number)
        self.record("owner approves the App-authored PR", ALLOW, ok, why)
        ok, why = False, ""
        for _ in range(5):
            ok, why = self.merge("gate", number)
            if ok:
                break
            time.sleep(3)
        self.record("trunk PR merges after the owner's approval", ALLOW, ok, why)
        self.finish()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner", required=True)
    parser.add_argument("--repo", required=True)
    args = parser.parse_args()
    if not os.environ.get("GH_OWNER_TOKEN"):
        sys.exit("GH_OWNER_TOKEN is not set")
    Run(args.owner, args.repo).run()


if __name__ == "__main__":
    main()
