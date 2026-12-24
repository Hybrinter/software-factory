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
import re
import subprocess
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from factory import audit, evidence
from factory.config import RepoConfig
from factory.contract import CONTRACT_PATH, ContractError
from factory.gate import (
    State,
    Verdict,
    checks_holds,
    evaluate_brief,
    evaluate_component,
    evaluate_decision,
    evaluate_sync,
    evaluate_trunk,
    failed,
    lands_without_owner,
    merge_records,
    read_contract,
    read_plan,
    rebuild_report,
    standing,
)
from factory.git import Repo
from factory.github import App, Client, GitHubError, app_record, state_dir
from factory.runner import CheckCache, PodmanRunner, check_workers

CHECK_NAME = "factory/gate"
# The daemon posts the reviewer's result as a pull request review from the agent App,
# on the commit it reviewed, with one of these markers in the body. Builders hold no
# GitHub credential, so nothing else can post as that App.
REVIEW_PASS = "<!-- factory:review verdict=pass -->"
REVIEW_BLOCK = "<!-- factory:review verdict=block -->"
# In the body when the reviewer was from the builder's own vendor. A repository that sets
# `strict_cross_vendor` does not accept it.
REVIEW_SAME_VENDOR = "<!-- factory:review vendor=same -->"
NIGHTLY_CHECK = "factory/nightly"
# A neutral or skipped conclusion satisfies a required check on GitHub, so the gate
# never reports one: anything that is not green must block.
CONCLUSIONS = {State.GREEN: "success", State.FAILED: "failure", State.REVIEW: "action_required",
               State.PENDING: None}
# A repository's own CI may be required beside the gate's check, and take longer than it.
# How long the gate waits for that before it reports that GitHub would not merge.
AWAIT_S, AWAIT_EVERY_S = 1800, 20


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
    def __init__(self, config: RepoConfig, gate_app: App | None = None) -> None:
        self.config = config
        self.app = gate_app or App("gate")
        self.github = Client(config.repo, self.app.token)
        self.state = state_dir()
        self.mirror_path = self.state / "repos" / f"{config.repo.replace('/', '--')}.git"
        self.mirror = Repo(self.mirror_path)
        self.check_cache = CheckCache(self.state / "check-cache.json")
        self.runners: list[PodmanRunner] = []  # those made for the decision in hand
        self.started: float | None = None  # when the decision in hand was begun

    # -- local copy of the repository -----------------------------------------
    def fetch(self, refs: tuple[str, ...] | None = None) -> None:
        url = f"https://github.com/{self.config.repo}.git"
        if not self.mirror_path.exists():
            self.mirror_path.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "init", "-q", "--bare", str(self.mirror_path)], check=True)
            refs = None
        # The token goes in through the environment, never the command line.
        basic = base64.b64encode(f"x-access-token:{self.app.token()}".encode()).decode()
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_CONFIG_COUNT="2",
                   GIT_CONFIG_KEY_0="http.https://github.com/.extraheader",
                   GIT_CONFIG_VALUE_0=f"Authorization: Basic {basic}",
                   GIT_CONFIG_KEY_1="credential.helper", GIT_CONFIG_VALUE_1="")
        if refs:
            specs = [f"+refs/heads/{ref}:refs/heads/{ref}" for ref in dict.fromkeys(refs) if ref]
            if specs:
                done = subprocess.run(
                    ["git", "fetch", "-q", "--no-tags", url, *specs],
                    cwd=self.mirror_path, capture_output=True, text=True, env=env)
                if done.returncode == 0:
                    return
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

    def runner(self, contract, trusted: str) -> PodmanRunner:
        """A runner for this target: with its data directories, and keeping every log
        when the repository asks for an audit archive."""
        made = PodmanRunner(self.mirror, contract, trusted, data_root=self.config.data_dir(),
                            keep_logs=contract.audit_profile == "traceability",
                            cache=getattr(self, "check_cache", None))
        self.runners.append(made)
        return made

    def runner_factory(self):
        return self.runner

    def reviewer_result(self, number: int, head: str, strict: bool = False
                        ) -> tuple[bool, str] | None:
        """The reviewer's latest result on exactly this commit, as the daemon posted it.
        With `strict`, a review by a model from the builder's vendor does not count."""
        reviewer = app_record("agent")["slug"] + "[bot]"
        latest = None
        for review in self.github.pages(f"/pulls/{number}/reviews"):
            body = review.get("body") or ""
            if (review.get("user") or {}).get("login") != reviewer or review["commit_id"] != head:
                continue
            if strict and REVIEW_SAME_VENDOR in body:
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

        self.fetch((base_ref, head_ref, self.config.trunk))
        self.runners = []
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
            strict = bool(contract and contract.strict_cross_vendor)
            verdict = evaluate_component(self.mirror, base, head, target.slug, target.component,
                                         self.runner_factory(), approved=approved,
                                         flagged=self.flagged_checks(), status_lookup=status,
                                         review_lookup=lambda: self.reviewer_result(
                                             pull["number"], head, strict))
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

    def audited(self, head: str) -> bool:
        """Whether the commit's own contract asks for an audit archive."""
        try:
            contract = read_contract(self.mirror, head)
        except ContractError:
            return False
        return contract is not None and contract.audit_profile == "traceability"

    def archive(self, number: int, pull: dict, target: Target, verdict: Verdict, head: str,
                approved: bool, merged: bool | None, body: str | None) -> None:
        """Keep everything this decision rests on (design section 2.4.1,
        `audit_profile: traceability`)."""
        where = audit.folder(self.state, self.config.name, target.slug, target.kind.value,
                             number, head)
        if merged and audit.set_merged(where, merged):
            return
        runner = self.runners[-1] if self.runners else None
        contract = runner.contract if runner else None
        manifest = {
            "repo": self.config.repo, "target": self.config.name, "pr": number,
            "kind": target.kind.value, "slug": target.slug, "component": target.component,
            "base_ref": pull["base"]["ref"], "head": head, "state": verdict.state.value,
            "approved": approved, "merged": merged, "seed": verdict.seed,
            "seed_env": contract.environment.seed_env if contract else None,
            "reasons": verdict.reasons, "report": verdict.report,
            "built_tree": verdict.build.built_tree if verdict.build else None,
            "rows": [{"row": r.row, "check": r.check, "before": r.before,
                      "tree_before": r.tree_before, "sha256": r.sha256} for r in verdict.rows],
            "image": audit.image(runner._image if runner else None),
            "containerfile": (self.mirror.entry_at(runner.trusted,
                                                   contract.environment.containerfile) or
                              (None, None))[1] if runner else None,
            "data": [{"path": m.path, "sha256": m.sha256}
                     for m in (contract.environment.data if contract else ())],
            "tools": audit.tools(),
        }
        documents = {"verdict.md": verdict.markdown() + "\n"}
        if body is not None:
            documents["evidence.md"] = body
        audit.write(where, manifest, documents, verdict.outcomes)

    def write_report(self, pull: dict, target: Target, verdict: Verdict, head: str,
                     archive: str | None = None, landing: dict | None = None) -> str | None:
        """Put the evidence report in the acceptance pull request's body, and return it."""
        base = self.mirror.commit(f"refs/heads/{pull['base']['ref']}")
        try:
            contract = read_contract(self.mirror, head)
            plan = read_plan(self.mirror, head, target.slug, contract) if contract else None
        except (ContractError, ValueError):
            plan = None
        if plan is None:
            return None
        merged = merge_records(self.records(target.slug), target.slug)
        samples = []
        for component, number in evidence.pick_samples(head, merged):
            status, data = self.github.request("GET", f"/pulls/{number}")
            body = (data.get("body") or "") if status == 200 else ""
            samples.append(evidence.Sample(component, number, body.split("\n\n")[0]))
        body = evidence.report(
            self.mirror, base, head, plan, contract, state=verdict.state.value,
            reasons=verdict.reasons, outcomes=verdict.outcomes, rows=verdict.rows,
            seed=verdict.seed, merged=merged, samples=samples, rebuilt=verdict.report,
            archive=archive, landing=landing)
        body = evidence.carry_ticks(pull.get("body") or "", body)
        if body != (pull.get("body") or ""):
            self.github.request("PATCH", f"/pulls/{pull['number']}", {"body": body})
        return body

    def settle(self, number: int, pull: dict) -> tuple[Target, Verdict | None]:
        """A pull request that is no longer open. If the gate was stopped between merging
        it and writing that down, the record is completed here from what it wrote just
        before the merge, so the evidence for the feature is not lost."""
        closed = Target(Kind.NOT_OURS, why="closed"), None
        head = pull["head"]["sha"]
        if not pull.get("merged"):
            return closed
        mine = [r for r in self.records() if r.get("pr") == number and r.get("head") == head]
        if any(r.get("merged") for r in mine):
            return closed
        intent = next((r for r in reversed(mine) if r.get("state") == State.GREEN.value
                       and r.get("merging")), None)
        if intent is None:
            return closed
        entry = {**intent, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "merged": True,
                 "settled": True}
        entry.pop("merging", None)
        self.append(entry)
        target = Target(Kind(intent["kind"]), slug=intent.get("slug"),
                        component=intent.get("component"))
        return target, Verdict(State.GREEN, "Merged", ["The gate merged this before it was "
                                                       "stopped."], merged=True)

    def handle(self, number: int, merge: bool = True) -> tuple[Target, Verdict | None]:
        """Evaluate a pull request, report the check, and merge it if green."""
        self.started = time.time()
        pull = self.github.pull(number)
        if pull["state"] != "open":
            return self.settle(number, pull)
        target, verdict, head, approved = self.decide(pull)
        if verdict is None:
            return target, None
        acceptance = target.kind is Kind.ACCEPTANCE and verdict.state is not State.PENDING
        landing = self.landing_of(pull, target, verdict, head, approved) if acceptance else None
        hold = verdict.hold = landing["hold"] if landing else None
        if hold:
            self.github.report_check(CHECK_NAME, head, "action_required", f"review: {hold}",
                                     f"{hold}\n\n{verdict.markdown()}")
        else:
            self.github.report_check(CHECK_NAME, head, CONCLUSIONS[verdict.state],
                                     f"{verdict.state.value}: {verdict.title}",
                                     verdict.markdown())
        # An audit archive is kept for every decision the gate reaches on a repository
        # that asks for one. It is written before a merge, so no merge is without it.
        keep = verdict.state is not State.PENDING and self.audited(head)
        body = None
        if acceptance:
            where = audit.folder(self.state, self.config.name, target.slug, target.kind.value,
                                 number, head)
            body = self.write_report(pull, target, verdict, head,
                                     str(where) if keep else None, landing=landing)
        if keep:
            self.archive(number, pull, target, verdict, head, approved, None, body)
        merged = None
        # A finished feature lands only once the owner has approved it, unless the contract's
        # `landing` lets it land alone; until then the gate leaves the pull request be.
        waiting_for_owner = target.kind is Kind.ACCEPTANCE and not approved \
            and not (landing and landing["alone"])
        if verdict.state is State.GREEN and merge and not waiting_for_owner:
            # Written down first: if the gate is stopped between the merge and the record
            # of it, `settle` completes the record from this one.
            self.record(number, pull, target, verdict, head, None, approved, merging=True,
                        landing=landing)
            merged, message = self.merge(number, pull["base"]["ref"], head)
            if not merged:
                verdict.refused = message
                verdict.reasons.append(f"GitHub did not merge it: {message}")
        verdict.merged = merged
        self.record(number, pull, target, verdict, head, merged, approved, landing=landing)
        if keep and merged is not None:
            self.archive(number, pull, target, verdict, head, approved, merged, body)
        return target, verdict

    def merge(self, number: int, base_ref: str, head: str) -> tuple[bool, str]:
        """Merge a green pull request. GitHub refuses at first: it computes mergeability a
        moment after the check is reported, and other required checks may still run."""
        deadline = time.monotonic() + AWAIT_S
        tries = 0
        while True:
            merged, message = self.github.merge(number, head)
            if merged:
                return True, message
            if time.monotonic() < deadline and self.awaited(base_ref, head):
                time.sleep(AWAIT_EVERY_S)
                continue
            tries += 1
            if tries == 5:
                return False, message
            time.sleep(1 + tries)

    def awaited(self, base_ref: str, head: str) -> list[str]:
        """The checks a branch requires, beside the gate's own, that have not finished on a
        commit. Empty if GitHub cannot say."""
        try:
            status, rules = self.github.request(
                "GET", f"/rules/branches/{urllib.parse.quote(base_ref, safe='')}")
            if status != 200 or not isinstance(rules, list):
                return []
            names = {check["context"] for rule in rules
                     if rule.get("type") == "required_status_checks"
                     for check in rule["parameters"]["required_status_checks"]}
            return sorted(name for name in names - {CHECK_NAME}
                          if self.github.status_state(head, name) is None)
        except (GitHubError, OSError, KeyError, TypeError):
            return []

    # -- landing without the owner -------------------------------------------------
    def landing_of(self, pull: dict, target: Target, verdict: Verdict, head: str,
                   approved: bool) -> dict:
        """The landing record for one acceptance decision, and whether the check is held."""
        error = None
        try:
            self.observe()
        except Exception as err:  # the record could not be read: nothing lands alone
            error = f"{type(err).__name__}: {err}"[:300]
        mode = "approve"
        kind = "analysis"
        trusted = plan = None
        try:
            trusted = read_contract(self.mirror, f"refs/heads/{pull['base']['ref']}")
            if trusted is not None:
                mode = trusted.landing
        except Exception:
            mode = "approve"
        try:
            head_contract = read_contract(self.mirror, head)
            plan = read_plan(self.mirror, head, target.slug, head_contract) \
                if head_contract else None
            if plan is not None:
                kind = plan.kind
        except Exception:
            kind = "analysis"
        record = standing(self.records())
        green = verdict.state is State.GREEN
        alone = green and error is None and lands_without_owner(mode, kind, record)
        hold = None
        held: list[str] = []
        if mode == "checks" and green:
            held = ["the landing record could not be read"] if error is not None else \
                self.checks_hold(pull, plan, trusted, verdict, head)
            alone = not held
            if held and not approved:
                hold = "; ".join(held) + evidence.HELD
        if mode == "auto" and green and not approved and not alone:
            if kind == "analysis":
                hold = "an analysis never lands automatically; waiting for the owner's approval"
            elif error is not None:
                hold = "the landing record could not be read; waiting for the owner's approval"
            else:
                hold = (f"{record.clean} clean acceptances out of the {record.needed} needed; "
                        "waiting for the owner's approval")
        landing = {"mode": mode, "alone": alone, "clean": record.clean,
                   "needed": record.needed, "reset": record.reset, "hold": hold}
        if held:
            landing["held"] = "; ".join(held)
        if error is not None:
            landing["error"] = error
        return landing

    def checks_hold(self, pull: dict, plan, trusted, verdict: Verdict, head: str) -> list[str]:
        """Why a feature waits for the owner under `landing: checks`. If that cannot be
        worked out, it waits."""
        if plan is None:
            return ["its plan could not be read"]
        try:
            base = f"refs/heads/{pull['base']['ref']}"
            changed = [entry.path for entry in self.mirror.diff(base, head)]
            return checks_holds(plan, trusted, changed, verdict.rows, self.records(),
                                self.flagged_checks())
        except Exception as err:
            return [f"whether it may land alone could not be worked out ({type(err).__name__})"]

    def observe(self) -> list[dict]:
        """Write down rejections, reverts, escaped issues and problem ticks not yet
        recorded. Raises on a GitHub or git error, with nothing appended."""
        trunk = self.config.trunk
        now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        known = {(r.get("event"), r.get("ref")) for r in self.records()
                 if r.get("kind") == "landing"}
        found: list[dict] = []

        def add(event: str, ref: str, at: str | None, slug: str | None) -> None:
            if (event, ref) in known:
                return
            known.add((event, ref))
            found.append({"at": at or now, "seen": now, "repo": self.config.repo,
                          "target": self.config.name, "kind": "landing", "event": event,
                          "ref": ref, "slug": slug})

        for pull in self.github.pages(f"/pulls?state=closed&base={trunk}"):
            if (pull.get("base") or {}).get("ref") != trunk:
                continue
            slug = self.config.slug_of((pull.get("head") or {}).get("ref") or "")
            if slug is None:
                continue
            if pull.get("merged_at") is None:
                add("rejected", f"#{pull['number']}", pull.get("closed_at"), slug)
            else:
                for sampled, answer in evidence.sample_answers(pull.get("body") or "").items():
                    if answer == "problem":
                        add("problem", f"#{pull['number']}:#{sampled}", now, slug)

        mine, others = set(), set()
        path = self.state / "gate-records.jsonl"
        if path.exists():
            for line in path.read_text().splitlines():
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(entry, dict) or entry.get("repo") != self.config.repo \
                        or not isinstance(entry.get("pr"), int):
                    continue
                if entry.get("target", self.config.name) == self.config.name:
                    mine.add(entry["pr"])
                else:
                    others.add(entry["pr"])
        for issue in self.github.pages("/issues?state=all&labels=escaped"):
            if "pull_request" in issue:
                continue
            named = {int(n) for n in re.findall(
                r"#(\d+)", f"{issue.get('title') or ''}\n{issue.get('body') or ''}")}
            if named & mine or not (named & others):
                add("escaped", f"#{issue['number']}", issue.get("created_at"), None)

        log = self.mirror.run("log", f"refs/heads/{trunk}", "--format=%H%x00%cI%x00%B%x01"
                              ).stdout.decode("utf-8", "replace")
        for chunk in log.split("\x01"):
            parts = chunk.strip("\n").split("\x00", 2)
            if len(parts) == 3 and re.search(r"This reverts commit [0-9a-fA-F]{7,40}", parts[2]):
                add("reverted", parts[0].strip(), parts[1], None)

        for entry in found:
            self.append(entry)
        return found

    def append(self, entry: dict) -> None:
        self.state.mkdir(parents=True, exist_ok=True)
        with (self.state / "gate-records.jsonl").open("a") as handle:
            handle.write(json.dumps(entry) + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def record(self, number: int, pull: dict, target: Target, verdict: Verdict, head: str,
               merged: bool | None, approved: bool = False, merging: bool = False,
               landing: dict | None = None) -> None:
        """Append what the gate saw. The evidence report is built from these records."""
        entry = {
            "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "started": self.started,
            "repo": self.config.repo,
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
        if verdict.report is not None:
            entry["report"] = {k: v for k, v in verdict.report.items() if k != "paths"}
        if merging:
            entry["merging"] = True
        if landing is not None:
            entry["landing"] = landing
        self.append(entry)

    # -- the nightly stage -------------------------------------------------------
    def nightly(self, slugs: list[str], ref: str | None = None, doctor: bool = True) -> dict:
        """Run the checks marked `stage: nightly` on the trunk and on each open feature
        branch, and audit the trunk's checks (design sections 2.4.1 and 2.6.4). Needs no
        model. Each result is reported on its commit as `factory/nightly`, which nothing
        requires, and written to the gate's records."""
        from factory.doctor import audit as audit_checks

        self.fetch()
        branches = [ref] if ref else [self.config.trunk,
                                      *(self.config.feature_branch(s) for s in slugs)]
        found = {"target": self.config.name, "branches": [], "doctor": None}
        for branch in branches:
            try:
                commit = self.mirror.commit(f"refs/heads/{branch}")
            except Exception:
                continue  # the branch is gone
            entry = {"branch": branch, "commit": commit, "checks": [], "problem": None}
            found["branches"].append(entry)
            try:
                contract = read_contract(self.mirror, commit)
            except ContractError as err:
                entry["problem"] = "invalid contract: " + "; ".join(err.problems)[:500]
                continue
            if contract is None:
                continue
            runner = PodmanRunner(self.mirror, contract, commit,
                                  data_root=self.config.data_dir())
            tree = self.mirror.tree(commit)
            nightly_checks = [check for check in contract.checks
                              if check.stage == "nightly" and check.run is not None]
            has_report = contract.report is not None and any(
                contract.report.holds(path) for path in self.mirror.files(tree))
            workers = check_workers(contract, len(nightly_checks) + int(has_report))
            if workers > 1:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    check_futs = [pool.submit(runner.run, check, tree) for check in nightly_checks]
                    report_fut = pool.submit(rebuild_report, self.mirror, runner, contract, tree) \
                        if has_report else None
                    outcomes = [f.result() for f in check_futs]
                    if report_fut is not None:
                        outcomes.append(report_fut.result()[0])
            else:
                outcomes = [runner.run(check, tree) for check in nightly_checks]
                # A committed report must still come out of its build: a later change to the
                # code it rests on would otherwise leave it stale without anyone noticing.
                if has_report:
                    outcomes.append(rebuild_report(self.mirror, runner, contract, tree)[0])
            entry["seed"] = runner.seed
            entry["checks"] = [{"id": o.check_id, "kind": o.kind, "passed": o.passed,
                                "timed_out": o.timed_out, "seconds": round(o.seconds, 1),
                                "tail": "" if o.passed else o.tail[-3000:], "log": o.log}
                               for o in outcomes]
            if outcomes:
                bad = [o.check_id for o in outcomes if not o.passed]
                summary = "\n".join(f"- `{o.check_id}` ({o.kind}): "
                                    f"{'pass' if o.passed else 'FAIL'} in {o.seconds:.0f}s"
                                    for o in outcomes)
                try:
                    self.github.report_check(
                        NIGHTLY_CHECK, commit, "failure" if bad else "success",
                        f"nightly: {len(outcomes) - len(bad)} of {len(outcomes)} passed",
                        summary + f"\n\nSeed: `{runner.seed}`.")
                except GitHubError:
                    pass  # the report is a convenience; the record below is what counts
            self.append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "repo": self.config.repo,
                         "target": self.config.name, "kind": "nightly", "base_ref": branch,
                         "head": commit, "seed": runner.seed,
                         "checks": [{k: v for k, v in c.items() if k not in ("tail", "log")}
                                    for c in entry["checks"]]})
        trunk = f"refs/heads/{self.config.trunk}"
        # A trunk with no contract yet has no checks to audit; that is not a failure.
        audited = doctor and ref is None and any(
            b["branch"] == self.config.trunk and b["problem"] is None
            for b in found["branches"]) and self.mirror.read(trunk, CONTRACT_PATH) is not None
        if audited:
            try:
                report = audit_checks(
                    self.mirror, trunk,
                    lambda contract, trusted: PodmanRunner(self.mirror, contract, trusted,
                                                           data_root=self.config.data_dir()),
                    ("component",), data_root=self.config.data_dir())
            except Exception as err:  # the audit must not cost the night's other results
                found["doctor"] = {"problems": [f"{type(err).__name__}: {err}"[:500]],
                                   "flagged": [], "healthy": False}
            else:
                found["doctor"] = {
                    "problems": [*report.problems, *report.data_problems,
                                 *([f"the report does not rebuild: {report.rebuild[:800]}"]
                                   if report.rebuild_failed else [])],
                    "flagged": list(report.flagged), "healthy": report.healthy}
                if not report.problems:
                    path = self.state / "doctor" / f"{self.config.name}.json"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps({
                        "commit": self.mirror.commit(trunk), "flagged": report.flagged,
                        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}) + "\n")
        return found
