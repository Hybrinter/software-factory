"""The gate's decision (design section 2.4.3).

Pure logic over a git repository and a runner: no GitHub, no agents. Given a pull
request's base and head commits, it says whether the change may merge, must wait,
or fails, and why. `factory.service` connects this to GitHub.
"""

from __future__ import annotations

import enum
import hashlib
from dataclasses import dataclass, field

from factory.contract import CONTRACT_PATH, Contract, ContractError, load_contract
from factory.git import Repo
from factory.plan import (
    SPECS_DIR,
    STAGED_SUFFIX,
    Plan,
    PlanError,
    acceptance_dir,
    load_plan,
    plan_path,
)
from factory.runner import Outcome, Runner
from factory.treebuilder import BuildResult, build


class State(enum.Enum):
    GREEN = "green"  # every condition holds; the gate merges this exact commit
    PENDING = "pending"  # nothing wrong, but not ready (the branch is behind)
    REVIEW = "review"  # only an approver's review on this commit is missing
    FAILED = "failed"


@dataclass
class RowRecord:
    """What the gate saw for one acceptance row."""

    row: str
    check: str
    before: str  # "red", "not shown red", "deferred to the feature stage"
    tree_before: str | None = None


@dataclass
class Verdict:
    state: State
    title: str
    reasons: list[str] = field(default_factory=list)
    review_reasons: list[str] = field(default_factory=list)
    outcomes: list[Outcome] = field(default_factory=list)
    rows: list[RowRecord] = field(default_factory=list)
    build: BuildResult | None = None
    seed: str | None = None
    changed_lines: int | None = None
    waiting: str | None = None  # when pending: "sync" or "reviewer"
    merged: bool | None = None  # set by the service once it has tried to merge

    def markdown(self) -> str:
        lines = [f"**{self.title}**", ""]
        for reason in self.reasons:
            lines.append(f"- {reason}")
        if self.review_reasons:
            lines += ["", "Waiting for an approver because:"]
            lines += [f"- {reason}" for reason in self.review_reasons]
        if self.outcomes:
            lines += ["", "| Check | Kind | Result | Time |", "| --- | --- | --- | --- |"]
            for outcome in self.outcomes:
                if outcome.passed:
                    result = "pass"
                elif outcome.timed_out:
                    result = "timed out"
                elif outcome.error:
                    result = "not run"
                else:
                    result = f"fail (exit {outcome.exit_code})"
                lines.append(f"| `{outcome.check_id}` | {outcome.kind} | {result} | "
                             f"{outcome.seconds:.0f}s |")
        if self.rows:
            lines += ["", "| Row | Judged by | Before the component |", "| --- | --- | --- |"]
            lines += [f"| {r.row} | `{r.check}` | {r.before} |" for r in self.rows]
        if self.seed is not None:
            lines += ["", f"Seed: `{self.seed}`"]
        for outcome in self.outcomes:
            if not outcome.passed and outcome.tail:
                lines += ["", f"<details><summary>Output of <code>{outcome.check_id}</code>"
                          "</summary>", "", "```", outcome.tail[-3000:], "```", "</details>"]
        return "\n".join(lines)


def failed(title: str, reasons: list[str], **extra) -> Verdict:
    return Verdict(State.FAILED, title, reasons, **extra)


# -- reading the trusted branch -------------------------------------------------


def read_contract(repo: Repo, treeish: str) -> Contract | None:
    """The contract on a branch. None if the repository has none; raises if invalid."""
    raw = repo.read(treeish, CONTRACT_PATH)
    return load_contract(raw) if raw is not None else None


def read_plan(repo: Repo, treeish: str, slug: str, contract: Contract) -> Plan | None:
    raw = repo.read(treeish, plan_path(slug))
    return load_plan(raw, slug, contract) if raw is not None else None


def protected_finals(repo: Repo, treeish: str, contract: Contract) -> frozenset[str]:
    """Final paths of the acceptance checks of every plan on a branch. Each is
    protected once promoted, wherever the plan placed it."""
    finals: set[str] = set()
    for path in repo.files(treeish):
        parts = path.split("/")
        if len(parts) == 3 and parts[0] == SPECS_DIR and parts[2] == "plan.yaml":
            try:
                plan = load_plan(repo.read(treeish, path), parts[1], contract)
            except PlanError:
                continue  # an old plan the current contract no longer validates
            finals.update(a.final for a in plan.acceptance)
    return frozenset(finals)


# -- the rules --------------------------------------------------------------------


def run_checks(runner: Runner, contract: Contract, tree: str, stages: tuple[str, ...],
               status_lookup=None) -> list[Outcome]:
    outcomes = []
    for check in contract.checks:
        if check.stage not in stages or not check.required:
            continue
        if check.status is not None:
            state = status_lookup(check.status) if status_lookup else None
            outcomes.append(Outcome(check.id, check.kind, tree, 0 if state else 1, 0.0,
                                    error=None if state is not None else
                                    f"status '{check.status}' has not been reported"))
        else:
            outcomes.append(runner.run(check, tree))
    return outcomes


def evaluate_component(repo: Repo, base: str, head: str, slug: str, component_name: str,
                       runner_factory, approved: bool = False,
                       flagged: frozenset[str] = frozenset(), status_lookup=None,
                       review_lookup=None) -> Verdict:
    """The auto-merge rule for a component pull request into the feature branch.

    `runner_factory(contract, trusted)` returns a Runner; `trusted` is the commit
    whose contract and container recipe define the checks. `review_lookup()` returns
    the reviewer's result for this commit: (True, text) for no blocking finding,
    (False, text) for a block, or None if the reviewer has not run. Without a lookup
    the fifth condition is not applied, which is only right where no reviewer exists."""
    title = f"Component {component_name}"
    if not repo.is_ancestor(base, head):
        return Verdict(State.PENDING, title,
                       ["The branch is behind the feature branch; it must be brought up to "
                        "date before the gate checks it."], waiting="sync")

    # An approver's review on this exact commit makes it trusted, protected files included.
    trusted = head if approved else base
    try:
        contract = read_contract(repo, trusted)
        if contract is None:
            return failed(title, [f"The repository has no {CONTRACT_PATH}."])
        plan = read_plan(repo, trusted, slug, contract)
    except (ContractError, PlanError) as err:
        return failed(title, [f"Invalid contract or plan: {p}" for p in err.problems])
    if plan is None:
        return failed(title, [f"No approved plan at {plan_path(slug)} on the feature branch."])
    component = plan.component(component_name)
    if component is None:
        return failed(title, [f"The plan has no component '{component_name}'."])

    # 1. The tree the gate builds must equal the pull request's tree.
    result = build(repo, base, head, contract, plan, component,
                   protected_finals(repo, base, contract), approved)
    if not result.equal:
        reasons = list(result.problems)
        reasons += [f"`{m.path}`: {m.reason}" for m in result.mismatched]
        return failed(title, reasons, build=result)

    reasons: list[str] = []
    finals = {p.acceptance.final for p in result.promoted}

    # 2. Size cap and forbidden patterns.
    counts = repo.changed_lines(base, head)
    counted = sum(counts.get(e.path, 0) for e in result.applied
                  if not contract.is_test(e.path) and e.path not in finals)
    cap = plan.max_changed_lines if plan.kind == "refactor" and plan.max_changed_lines \
        else contract.max_changed_lines
    if counted > cap:
        reasons.append(f"The change is {counted} lines outside tests; the cap is {cap}.")
    for entry in result.applied:
        if entry.deleted or entry.path in finals:
            continue
        for line in repo.added_lines(base, head, entry.path):
            for pattern in contract.forbid_patterns:
                if pattern.search(line):
                    reasons.append(f"`{entry.path}` adds a forbidden pattern "
                                   f"`{pattern.pattern}`: `{line.strip()[:80]}`")
    if reasons:
        return failed(title, reasons, build=result, changed_lines=counted)

    # 3. Which paths the declared checks do not reach. Decided after the checks run.
    review_reasons = []
    if not approved:
        for path in sorted({e.path for e in result.applied} | finals):
            why = contract.review_reason(path, flagged)
            if why:
                review_reasons.append(f"`{path}`: {why}")

    # 4. Every required per-component check passes on the built tree.
    runner = runner_factory(contract, trusted)
    outcomes = run_checks(runner, contract, result.built_tree, ("component",), status_lookup)
    verdict = Verdict(State.GREEN, title, build=result, outcomes=outcomes, seed=runner.seed,
                      changed_lines=counted, review_reasons=review_reasons)
    bad = [o for o in outcomes if not o.passed]
    if bad:
        verdict.state = State.FAILED
        verdict.reasons = [f"Check `{o.check_id}` " + ("timed out." if o.timed_out else
                           f"did not run: {o.error}" if o.error else "failed.") for o in bad]
        return verdict

    # Each promoted acceptance check must fail without the component, tried alone.
    for promotion in result.promoted:
        acceptance = promotion.acceptance
        judge = contract.check(acceptance.check)
        if judge.status is not None:
            verdict.rows.append(RowRecord(acceptance.row, judge.id, "not shown red"))
            continue
        if judge.stage != "component":
            verdict.rows.append(RowRecord(acceptance.row, judge.id,
                                          "deferred to the feature stage"))
            continue
        before = repo.build_tree(result.base_tree, [("100644", promotion.blob, acceptance.final)])
        outcome = runner.run(judge, before)
        if outcome.failed_cleanly:
            verdict.rows.append(RowRecord(acceptance.row, judge.id, "red", before))
        elif outcome.passed:
            verdict.state = State.FAILED
            verdict.reasons.append(
                f"Acceptance check {acceptance.row} already passes without this component, "
                "so it does not test the change.")
        else:
            verdict.state = State.FAILED
            verdict.reasons.append(
                f"Acceptance check {acceptance.row} could not be shown to fail before the "
                f"component: {'timed out' if outcome.timed_out else outcome.error}.")
    if verdict.state is State.FAILED:
        return verdict

    # 5. The reviewer has run and raised no blocking finding. It runs last, so no
    # reviewer quota is spent on a change the checks already refuse. An approver's
    # review on this commit outranks the model reviewer.
    if review_lookup is not None and not approved:
        review = review_lookup()
        if review is None:
            verdict.state, verdict.waiting = State.PENDING, "reviewer"
            verdict.reasons = ["Every check passed. Waiting for the reviewer."]
            return verdict
        passed, text = review
        if not passed:
            verdict.state = State.FAILED
            verdict.reasons = ["The reviewer raised a blocking finding."]
            verdict.reasons += [line for line in text.splitlines()
                                if line.strip() and not line.startswith("<!--")][:20]
            return verdict

    if review_reasons:
        verdict.state = State.REVIEW
        verdict.reasons = ["Every check passed. This change touches paths the repository's "
                           "checks do not cover well enough to merge without review."]
    else:
        verdict.reasons = ["The built tree equals the pull request, every required check "
                           "passed, and each promoted acceptance check was red before."]
    return verdict


def evaluate_brief(repo: Repo, base: str, head: str, slug: str, approved: bool) -> Verdict:
    """A brief pull request into a new feature branch (design section 2.4.3)."""
    title = f"Brief {slug}"
    if not repo.is_ancestor(base, head):
        return Verdict(State.PENDING, title, ["The branch is behind the feature branch."],
                       waiting="sync")
    try:
        contract = read_contract(repo, base)
    except ContractError as err:
        return failed(title, [f"Invalid contract: {p}" for p in err.problems])
    if contract is None:
        return failed(title, [f"The repository has no {CONTRACT_PATH}."])

    reasons = []
    prefix = f"{SPECS_DIR}/{slug}/"
    for entry in repo.diff(base, head):
        if not entry.path.startswith(prefix):
            reasons.append(f"`{entry.path}`: a brief may only change {prefix}")
        elif not entry.regular:
            reasons.append(f"`{entry.path}`: not a regular file")
    if reasons:
        return failed(title, reasons)

    try:
        plan = read_plan(repo, head, slug, contract)
    except PlanError as err:
        return failed(title, [f"plan.yaml: {p}" for p in err.problems])
    if plan is None:
        return failed(title, [f"{plan_path(slug)} is missing."])
    if repo.entry_at(head, f"{prefix}brief.md") is None:
        reasons.append(f"{prefix}brief.md is missing.")
    staged = {a.staged: a for a in plan.acceptance}
    for path, (_mode, sha) in repo.files(head).items():
        if not path.startswith(acceptance_dir(slug)):
            continue
        if not path.endswith(STAGED_SUFFIX):
            reasons.append(f"`{path}`: staged checks must end in {STAGED_SUFFIX} so that no "
                           "test runner collects them")
        elif path not in staged:
            reasons.append(f"`{path}`: not listed in plan.yaml")
        elif hashlib.sha256(repo.blob(sha)).hexdigest() != staged[path].sha256:
            reasons.append(f"`{path}`: does not match the hash in plan.yaml")
    for path in staged:
        if repo.entry_at(head, path) is None:
            reasons.append(f"`{path}`: listed in plan.yaml but missing")
    if reasons:
        return failed(title, reasons)

    if not approved:
        return Verdict(State.REVIEW, title, ["The brief is well formed."],
                       review_reasons=["A brief needs an approver's review on this exact commit."])
    return Verdict(State.GREEN, title, ["The brief is well formed and approved."])


def evaluate_trunk(repo: Repo, base: str, head: str, runner_factory, approved: bool,
                   slug: str | None = None, status_lookup=None) -> Verdict:
    """A pull request into the trunk: a finished feature (`slug` given) or a change
    the owner makes directly, such as the first contract."""
    title = f"Acceptance of {slug}" if slug else "Owner change"
    if not repo.is_ancestor(base, head):
        return Verdict(State.PENDING, title, ["The branch is behind the trunk; it needs a sync."],
                       waiting="sync")

    if slug is None and not approved:
        # Nothing but the owner's review on this commit admits such a change.
        return Verdict(State.REVIEW, title, ["Not checked yet."],
                       review_reasons=["A direct change to the trunk needs an approver's "
                                       "review on this exact commit before the gate runs it."])
    # Both kinds of head are trusted: an owner change was approved on this commit, and
    # a feature branch holds only what the gate merged or an approver reviewed.
    trusted = head
    try:
        contract = read_contract(repo, trusted)
    except ContractError as err:
        return failed(title, [f"Invalid contract: {p}" for p in err.problems])
    if contract is None:
        if slug is None:
            return Verdict(State.GREEN, title, ["Approved. The repository has no contract yet, "
                                                "so there are no checks to run."])
        return failed(title, [f"The repository has no {CONTRACT_PATH}."])

    reasons = []
    if slug is not None:
        try:
            plan = read_plan(repo, head, slug, contract)
        except PlanError as err:
            return failed(title, [f"plan.yaml: {p}" for p in err.problems])
        if plan is None:
            return failed(title, [f"{plan_path(slug)} is missing."])
        for acceptance in plan.acceptance:
            staged = repo.entry_at(head, acceptance.staged)
            final = repo.entry_at(head, acceptance.final)
            if staged is None or final is None or staged[1] != final[1]:
                reasons.append(f"Row {acceptance.row}: its check has not been promoted to "
                               f"`{acceptance.final}`, so component `{acceptance.component}` "
                               "has not merged.")
        if reasons:
            return failed(title, reasons)

    runner = runner_factory(contract, trusted)
    stages = ("component", "feature") if slug else ("component",)
    outcomes = run_checks(runner, contract, repo.tree(head), stages, status_lookup)
    verdict = Verdict(State.GREEN, title, outcomes=outcomes, seed=runner.seed)
    bad = [o for o in outcomes if not o.passed]
    if bad:
        verdict.state = State.FAILED
        verdict.reasons = [f"Check `{o.check_id}` " + ("timed out." if o.timed_out else
                           f"did not run: {o.error}" if o.error else "failed.") for o in bad]
    else:
        verdict.reasons = ["Every required check passed on this commit."]
    return verdict
