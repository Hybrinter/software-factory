"""The gate as a service: it reads a pull request from GitHub, decides with
`factory.gate`, reports `factory/gate`, and merges what is green.

This is the only code that holds the gate App's key. It is deterministic; it runs
no model and takes no instruction from repository content.
"""

from __future__ import annotations

import base64
import enum
import json
import os
import subprocess
import time
from dataclasses import dataclass

from factory import evidence
from factory.config import RepoConfig
from factory.contract import ContractError
from factory.gate import (
    State,
    Verdict,
    evaluate_brief,
    evaluate_component,
    evaluate_decision,
    evaluate_sync,
    evaluate_trunk,
    failed,
    merge_records,
    read_contract,
    read_plan,
)
from factory.git import Repo
from factory.github import App, Client, app_record, state_dir
from factory.runner import PodmanRunner

CHECK_NAME = "factory/gate"
# The daemon posts the reviewer's result as a pull request review from the agent App,
# on the commit it reviewed, with one of these markers in the body. Builders hold no
# GitHub credential, so nothing else can post as that App.
REVIEW_PASS = "<!-- factory:review verdict=pass -->"
REVIEW_BLOCK = "<!-- factory:review verdict=block -->"
# A neutral or skipped conclusion satisfies a required check on GitHub, so the gate
# never reports one: anything that is not green must block.
CONCLUSIONS = {State.GREEN: "success", State.FAILED: "failure", State.REVIEW: "action_required",
               State.PENDING: None}


class Kind(enum.Enum):
    COMPONENT = "component"
    BRIEF = "brief"
    DECISION = "decision"
    SYNC = "sync"
    ACCEPTANCE = "acceptance"
    OWNER = "owner change"
    UNSUPPORTED = "unsupported"
    NOT_OURS = "not ours"


@dataclass
class Target:
    kind: Kind
    slug: str | None = None
    component: str | None = None
    why: str = ""


def classify(config: RepoConfig, base_ref: str, head_ref: str, same_repo: bool) -> Target:
    """What a pull request is, from its branches alone."""
    into_trunk = base_ref == config.trunk
    slug = config.slug_of(base_ref)
    if not into_trunk and slug is None:
        return Target(Kind.NOT_OURS)
    if not same_repo:
        return Target(Kind.UNSUPPORTED, why="Pull requests from forks are not accepted.")
    if into_trunk:
        feature = config.slug_of(head_ref)
        if feature:
            return Target(Kind.ACCEPTANCE, slug=feature)
        return Target(Kind.OWNER)
    prefix = f"{config.work_prefix}{slug}/"
    if not head_ref.startswith(prefix) or "/" in head_ref[len(prefix):]:
        return Target(Kind.UNSUPPORTED, slug=slug,
                      why=f"The head branch must be `{prefix}<component>`.")
    name = head_ref[len(prefix):]
    if name == "brief":
        return Target(Kind.BRIEF, slug=slug)
    if name == "sync":
        return Target(Kind.SYNC, slug=slug)
    if name.startswith("decision"):
        return Target(Kind.DECISION, slug=slug)
    return Target(Kind.COMPONENT, slug=slug, component=name)


class GateService:
    def __init__(self, config: RepoConfig, gate_app: App | None = None,
                 require_review: bool = True) -> None:
        self.config = config
        self.require_review = require_review
        self.app = gate_app or App("gate")
        self.github = Client(config.repo, self.app.token)
        self.state = state_dir()
        self.mirror_path = self.state / "repos" / f"{config.repo.replace('/', '--')}.git"
        self.mirror = Repo(self.mirror_path)

    # -- local copy of the repository -----------------------------------------
    def fetch(self) -> None:
        url = f"https://github.com/{self.config.repo}.git"
        if not self.mirror_path.exists():
            self.mirror_path.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "init", "-q", "--bare", str(self.mirror_path)], check=True)
        # The token goes in through the environment, never the command line.
        basic = base64.b64encode(f"x-access-token:{self.app.token()}".encode()).decode()
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_CONFIG_COUNT="2",
                   GIT_CONFIG_KEY_0="http.https://github.com/.extraheader",
                   GIT_CONFIG_VALUE_0=f"Authorization: Basic {basic}",
                   GIT_CONFIG_KEY_1="credential.helper", GIT_CONFIG_VALUE_1="")
        done = subprocess.run(
            ["git", "fetch", "-q", "--prune", "--no-tags", url, "+refs/heads/*:refs/heads/*"],
            cwd=self.mirror_path, capture_output=True, text=True, env=env)
        if done.returncode != 0:
            raise RuntimeError(f"fetch failed: {done.stderr.strip()[:300]}")

    def flagged_checks(self) -> frozenset[str]:
        """Checks `factory doctor` flagged; they count for nothing until fixed."""
        path = self.state / "doctor" / f"{self.config.name}.json"
        if not path.exists():
            return frozenset()
        return frozenset(json.loads(path.read_text()).get("flagged", []))

    def runner_factory(self):
        return lambda contract, trusted: PodmanRunner(self.mirror, contract, trusted)

    def reviewer_result(self, number: int, head: str) -> tuple[bool, str] | None:
        """The reviewer's latest result on exactly this commit, as the daemon posted it."""
        reviewer = app_record("agent")["slug"] + "[bot]"
        latest = None
        for review in self.github.pages(f"/pulls/{number}/reviews"):
            body = review.get("body") or ""
            if (review.get("user") or {}).get("login") != reviewer or review["commit_id"] != head:
                continue
            if REVIEW_PASS in body:
                latest = (True, body)
            elif REVIEW_BLOCK in body:
                latest = (False, body)
        return latest

    # -- one pull request ------------------------------------------------------
    def decide(self, pull: dict) -> tuple[Target, Verdict | None, str, bool]:
        """Classify and evaluate one pull request. Also returns the head commit judged
        and whether an approver reviewed exactly that commit."""
        base_ref, head_ref = pull["base"]["ref"], pull["head"]["ref"]
        same_repo = (pull["head"]["repo"] or {}).get("full_name", "").lower() \
            == self.config.repo.lower()
        target = classify(self.config, base_ref, head_ref, same_repo)
        head = pull["head"]["sha"]
        if target.kind is Kind.NOT_OURS:
            return target, None, head, False
        if target.kind is Kind.UNSUPPORTED:
            return target, failed("Not accepted", [target.why]), head, False

        self.fetch()
        base = self.mirror.commit(f"refs/heads/{base_ref}")
        if self.mirror.commit(f"refs/heads/{head_ref}") != head:
            return target, Verdict(State.PENDING, "Waiting",
                                   ["The branch moved while the gate was reading it."]), head, False

        # Approvers always come from the trusted base, never from the pull request.
        try:
            contract = read_contract(self.mirror, base)
        except ContractError as err:
            verdict = failed("Invalid contract on the trusted branch", err.problems)
            return target, verdict, head, False
        approvers = {a.lower() for a in (contract.approvers if contract else self.config.owners)}
        approving = {a.lower() for a in self.github.approving_logins(pull["number"], head)}
        approved = bool(approvers & approving)

        def status(name: str):
            return self.github.status_state(head, name)

        if target.kind is Kind.COMPONENT:
            review = (lambda: self.reviewer_result(pull["number"], head)) \
                if self.require_review else None
            verdict = evaluate_component(self.mirror, base, head, target.slug, target.component,
                                         self.runner_factory(), approved=approved,
                                         flagged=self.flagged_checks(), status_lookup=status,
                                         review_lookup=review)
        elif target.kind is Kind.BRIEF:
            trunk = self.mirror.commit(f"refs/heads/{self.config.trunk}")
            verdict = evaluate_brief(self.mirror, base, head, target.slug, approved, trunk)
        elif target.kind is Kind.DECISION:
            verdict = evaluate_decision(self.mirror, base, head, target.slug,
                                        self.runner_factory(), approved, status_lookup=status)
        elif target.kind is Kind.SYNC:
            trunk = self.mirror.commit(f"refs/heads/{self.config.trunk}")
            verdict = evaluate_sync(self.mirror, base, head, trunk, self.runner_factory(),
                                    status_lookup=status)
        elif target.kind is Kind.ACCEPTANCE:
            verdict = evaluate_trunk(self.mirror, base, head, self.runner_factory(), approved,
                                     slug=target.slug, status_lookup=status,
                                     records=self.records(target.slug))
        else:
            verdict = evaluate_trunk(self.mirror, base, head, self.runner_factory(), approved,
                                     status_lookup=status)
        return target, verdict, head, approved

    # -- the gate's own records ------------------------------------------------
    def records(self, slug: str | None = None) -> list[dict]:
        """What the gate has recorded for this target, oldest first."""
        path = self.state / "gate-records.jsonl"
        if not path.exists():
            return []
        found = []
        for line in path.read_text().splitlines():
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            # Records written before targets had names carry the repository only.
            if entry.get("target", self.config.name) != self.config.name \
                    or entry.get("repo") != self.config.repo:
                continue
            if slug is None or entry.get("slug") == slug:
                found.append(entry)
        return found

    def write_report(self, pull: dict, target: Target, verdict: Verdict, head: str) -> None:
        """Put the evidence report in the acceptance pull request's body."""
        base = self.mirror.commit(f"refs/heads/{pull['base']['ref']}")
        try:
            contract = read_contract(self.mirror, head)
            plan = read_plan(self.mirror, head, target.slug, contract) if contract else None
        except (ContractError, ValueError):
            plan = None
        if plan is None:
            return
        merged = merge_records(self.records(target.slug), target.slug)
        samples = []
        for component, number in evidence.pick_samples(head, merged):
            status, data = self.github.request("GET", f"/pulls/{number}")
            body = (data.get("body") or "") if status == 200 else ""
            samples.append(evidence.Sample(component, number, body.split("\n\n")[0]))
        body = evidence.report(
            self.mirror, base, head, plan, contract, state=verdict.state.value,
            reasons=verdict.reasons, outcomes=verdict.outcomes, rows=verdict.rows,
            seed=verdict.seed, merged=merged, samples=samples)
        body = evidence.carry_ticks(pull.get("body") or "", body)
        if body != (pull.get("body") or ""):
            self.github.request("PATCH", f"/pulls/{pull['number']}", {"body": body})

    def handle(self, number: int, merge: bool = True) -> tuple[Target, Verdict | None]:
        """Evaluate a pull request, report the check, and merge it if green."""
        pull = self.github.pull(number)
        if pull["state"] != "open":
            return Target(Kind.NOT_OURS, why="closed"), None
        target, verdict, head, approved = self.decide(pull)
        if verdict is None:
            return target, None
        self.github.report_check(CHECK_NAME, head, CONCLUSIONS[verdict.state],
                                 f"{verdict.state.value}: {verdict.title}", verdict.markdown())
        if target.kind is Kind.ACCEPTANCE and verdict.state is not State.PENDING:
            self.write_report(pull, target, verdict, head)
        merged = None
        # A finished feature lands only once the owner has approved it; until then the
        # gate reports green and leaves the pull request alone.
        waiting_for_owner = target.kind is Kind.ACCEPTANCE and not approved
        if verdict.state is State.GREEN and merge and not waiting_for_owner:
            # GitHub computes mergeability a moment after the check is reported.
            for attempt in range(5):
                merged, message = self.github.merge(number, head)
                if merged:
                    break
                time.sleep(2 + attempt)
            if not merged:
                verdict.reasons.append(f"GitHub did not merge it: {message}")
        verdict.merged = merged
        self.record(number, pull, target, verdict, head, merged, approved)
        return target, verdict

    def record(self, number: int, pull: dict, target: Target, verdict: Verdict, head: str,
               merged: bool | None, approved: bool = False) -> None:
        """Append what the gate saw. The evidence report is built from these records."""
        entry = {
            "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "repo": self.config.repo,
            "target": self.config.name, "pr": number, "waiting": verdict.waiting,
            "kind": target.kind.value, "slug": target.slug, "component": target.component,
            "base_ref": pull["base"]["ref"], "head": head, "state": verdict.state.value,
            "merged": merged, "approved": approved, "seed": verdict.seed,
            "changed_lines": verdict.changed_lines,
            "reasons": verdict.reasons, "review_reasons": verdict.review_reasons,
            "built_tree": verdict.build.built_tree if verdict.build else None,
            "checks": [{"id": o.check_id, "kind": o.kind, "passed": o.passed,
                        "exit_code": o.exit_code, "seconds": round(o.seconds, 1),
                        "timed_out": o.timed_out, "tree": o.tree,
                        "evidence": list(o.evidence)} for o in verdict.outcomes],
            "rows": [{"row": r.row, "check": r.check, "before": r.before,
                      "tree_before": r.tree_before, "sha256": r.sha256} for r in verdict.rows],
        }
        self.state.mkdir(parents=True, exist_ok=True)
        with (self.state / "gate-records.jsonl").open("a") as handle:
            handle.write(json.dumps(entry) + "\n")

    def poll_once(self, merge: bool = True) -> list[tuple[int, Target, Verdict | None]]:
        """Evaluate every open pull request aimed at the trunk or a feature branch."""
        results = []
        for pull in sorted(self.github.open_pulls(), key=lambda p: p["number"]):
            base = pull["base"]["ref"]
            if base == self.config.trunk or self.config.slug_of(base):
                target, verdict = self.handle(pull["number"], merge=merge)
                results.append((pull["number"], target, verdict))
        return results

