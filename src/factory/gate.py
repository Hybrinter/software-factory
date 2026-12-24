"""The gate's decision (design section 2.4.3).

Pure logic over a git repository and a runner: no GitHub, no agents. Given a pull
request's base and head commits, it says whether the change may merge, must wait,
or fails, and why. `factory.service` connects this to GitHub.
"""

from __future__ import annotations

import enum
import hashlib
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path

from factory.brief import brief_path, render_brief
from factory.contract import CONTRACT_PATH, Contract, ContractError, load_contract
from factory.git import Repo
from factory.globs import matches_any
from factory.live import QUEUED, note_check
from factory.plan import (
    SPECS_DIR,
    STAGED_SUFFIX,
    Plan,
    PlanError,
    acceptance_dir,
    load_plan,
    plan_path,
)
from factory.rebuild import compare
from factory.runner import (
    EVIDENCE_ENV,
    REPORT_ID,
    REPORT_KIND,
    Outcome,
    Runner,
    check_workers,
    outcome_from_dict,
    outcome_to_dict,
    run_red,
)
from factory.treebuilder import BuildResult, build

# Only an approved acceptance check may report a measurement. A component that wrote
# to the evidence file could put its own numbers in front of the owner.
BUILTIN_FORBIDDEN = (re.compile(EVIDENCE_ENV),)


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
    sha256: str | None = None  # the approved check this record is about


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
    report: dict | None = None  # what the report's rebuild compared, when it was rebuilt
    hold: str | None = None  # why a green acceptance waits for the owner all the same
    refused: str | None = None  # what GitHub said when it would not merge a green one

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
    selected = [check for check in contract.checks if check.stage in stages and check.required]
    runnable = [check for check in selected if check.status is None]
    workers = check_workers(contract, len(runnable))
    for check in runnable:
        note_check(check.id, QUEUED)
    ran: dict[str, Outcome] = {}
    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {check.id: pool.submit(runner.run, check, tree) for check in runnable}
            for check_id, future in futures.items():
                ran[check_id] = future.result()
    else:
        for check in runnable:
            ran[check.id] = runner.run(check, tree)
    outcomes = []
    for check in selected:
        if check.status is not None:
            state = status_lookup(check.status) if status_lookup else None
            outcomes.append(Outcome(check.id, check.kind, tree, 0 if state else 1, 0.0,
                                    error=None if state is not None else
                                    f"status '{check.status}' has not been reported"))
        else:
            outcomes.append(ran[check.id])
    return outcomes


def runner_for(repo: Repo, runner_factory, contract: Contract, trusted: str, base: str,
               tree: str) -> Runner:
    """A runner that can tell its checks what turned `base` into the tree under test."""
    runner = runner_factory(contract, trusted)
    runner.changed = tuple(sorted(entry.path for entry in repo.diff(base, tree)))
    return runner


def rebuild_report(repo: Repo, runner: Runner, contract: Contract,
                   tree: str) -> tuple[Outcome, dict]:
    """Build the report from `tree` in the clean environment and compare what comes out
    with the copy committed in that tree (design section 2.5.2). The outcome fails if
    the build fails or the two differ; its text says where."""
    report = contract.report
    shown = {"build": report.build, "output": report.output, "rtol": report.rtol,
             "atol": report.atol, "same": False}
    cache = getattr(runner, "cache", None)
    key = None
    if cache is not None and hasattr(runner, "prepare") and hasattr(runner, "rebuild_cache_key"):
        image, err = runner.prepare()
        if err or image is None:
            return Outcome(REPORT_ID, REPORT_KIND, tree, None, 0.0, error=err), shown
        key = runner.rebuild_cache_key(report, tree, image)
        hit = cache.get(key)
        if hit and isinstance(hit.get("outcome"), dict) and isinstance(hit.get("shown"), dict):
            cached = outcome_from_dict(hit["outcome"], seconds=0.0)
            cached_shown = dict(hit["shown"])
            keep_logs = getattr(runner, "keep_logs", False)
            if cached.passed and cached_shown.get("same") and (
                    not keep_logs or (cached.log and Path(cached.log).is_file())):
                with runner._lock:
                    if not runner._ran_live and not runner._adopted_seed and hit.get("seed"):
                        runner.seed = str(hit["seed"])
                        runner._adopted_seed = True
                return cached, cached_shown
    outcome, written = runner.rebuild(report, tree)
    if not outcome.passed:
        return outcome, shown
    committed = {path: repo.blob(sha) for path, (_mode, sha) in repo.files(tree).items()
                 if report.holds(path)}
    found = compare(committed, written, report.rtol, report.atol)
    shown.update(same=found.same, files=found.files, numbers=found.numbers,
                 largest=found.largest, opaque=list(found.opaque),
                 paths=sorted(committed), problems=list(found.problems))
    if found.same:
        final_outcome = replace(outcome, tail=found.summary(report.rtol, report.atol))
        if cache is not None and key is not None:
            cache.put(key, {"seed": runner.seed, "outcome": outcome_to_dict(final_outcome),
                            "shown": shown})
        return final_outcome, shown
    text = ("The report's build ran, and what it wrote is not what is committed under "
            f"`{report.output}`. Every number in the committed report must be the one the "
            "build computes.\n\n" + "\n".join(f"- {p}" for p in found.problems))
    return replace(outcome, exit_code=1, tail=text), shown


def touches_report(contract: Contract, paths) -> bool:
    return contract.report is not None and any(contract.report.holds(p) for p in paths)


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
    # A report's output is written by its build command, so it is not counted as work.
    counted = sum(counts.get(e.path, 0) for e in result.applied
                  if not contract.is_test(e.path) and e.path not in finals
                  and not touches_report(contract, [e.path]))
    cap = plan.max_changed_lines if plan.kind == "refactor" and plan.max_changed_lines \
        else contract.max_changed_lines
    if counted > cap:
        reasons.append(f"The change is {counted} lines outside tests; the cap is {cap}.")
    for entry in result.applied:
        if entry.deleted or entry.path in finals:
            continue
        for line in repo.added_lines(base, head, entry.path):
            for pattern in (*contract.forbid_patterns, *BUILTIN_FORBIDDEN):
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
    runner = runner_for(repo, runner_factory, contract, trusted, base, result.built_tree)
    outcomes = run_checks(runner, contract, result.built_tree, ("component",), status_lookup)
    verdict = Verdict(State.GREEN, title, build=result, outcomes=outcomes, seed=runner.seed,
                      changed_lines=counted, review_reasons=review_reasons)
    bad = failing(outcomes)
    if bad:
        verdict.state, verdict.reasons = State.FAILED, bad
        return verdict

    # A change to a report's committed output must be what the report's build writes,
    # and each promoted acceptance check must fail without the component, tried alone.
    need_rebuild = touches_report(contract, [e.path for e in result.applied])
    red_tasks: list[tuple[int, object, object, str]] = []
    for index, promotion in enumerate(result.promoted):
        acceptance = promotion.acceptance
        judge = contract.check(acceptance.check)
        if judge.status is None and judge.stage == "component":
            before = repo.build_tree(result.base_tree, [("100644", promotion.blob,
                                                         acceptance.final)])
            red_tasks.append((index, promotion, judge, before))

    total_tasks = len(red_tasks) + (1 if need_rebuild else 0)
    workers = check_workers(contract, total_tasks)
    red_outcomes: dict[int, Outcome] = {}
    rebuild_result: tuple[Outcome, dict] | None = None
    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            rebuild_fut = pool.submit(rebuild_report, repo, runner, contract, result.built_tree) \
                if need_rebuild else None
            red_futs = {index: pool.submit(run_red, runner, judge, before)
                        for index, _promotion, judge, before in red_tasks}
            if rebuild_fut is not None:
                rebuild_result = rebuild_fut.result()
            for index, fut in red_futs.items():
                red_outcomes[index] = fut.result()
    else:
        if need_rebuild:
            rebuild_result = rebuild_report(repo, runner, contract, result.built_tree)
        if rebuild_result is None or rebuild_result[0].passed:
            for index, _promotion, judge, before in red_tasks:
                red_outcomes[index] = run_red(runner, judge, before)

    if rebuild_result is not None:
        outcome, verdict.report = rebuild_result
        verdict.outcomes.append(outcome)
        if not outcome.passed:
            verdict.state, verdict.reasons = State.FAILED, failing([outcome])
            return verdict

    before_by_index = {index: before for index, _p, _j, before in red_tasks}
    for index, promotion in enumerate(result.promoted):
        acceptance = promotion.acceptance
        judge = contract.check(acceptance.check)
        if judge.status is not None:
            verdict.rows.append(RowRecord(acceptance.row, judge.id, "not shown red",
                                          sha256=acceptance.sha256))
            continue
        if judge.stage != "component":
            verdict.rows.append(RowRecord(acceptance.row, judge.id,
                                          "deferred to the feature stage",
                                          sha256=acceptance.sha256))
            continue
        before = before_by_index[index]
        outcome = red_outcomes[index]
        if outcome.failed_cleanly:
            verdict.rows.append(RowRecord(acceptance.row, judge.id, "red", before,
                                          acceptance.sha256))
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
    # reviewer quota is spent on a change the checks already refuse, and not at all on
    # one that only an approver can merge. An approver's review on this commit outranks
    # the model reviewer. A block that was posted stands either way.
    if review_lookup is not None and not approved:
        review = review_lookup()
        if review is None and not review_reasons:
            verdict.state, verdict.waiting = State.PENDING, "reviewer"
            verdict.reasons = ["Every check passed. Waiting for the reviewer."]
            return verdict
        passed, text = review or (True, "")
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


def spec_problems(repo: Repo, base: str, head: str, slug: str, contract: Contract,
                  what: str, removable: frozenset[str] = frozenset()
                  ) -> tuple[Plan | None, list[str]]:
    """Whether a pull request that changes a feature's specification is well formed: it
    touches nothing else, its plan is valid, its staged checks match the plan's hashes,
    and its brief is exactly the plan rendered for a person. `removable` are files outside
    the specification that it may delete, and not change."""
    reasons = []
    prefix = f"{SPECS_DIR}/{slug}/"
    for entry in repo.diff(base, head):
        if entry.deleted and entry.path in removable:
            continue
        if not entry.path.startswith(prefix):
            reasons.append(f"`{entry.path}`: {what} may only change {prefix}")
        elif not entry.regular:
            reasons.append(f"`{entry.path}`: not a regular file")
    if reasons:
        return None, reasons

    try:
        plan = read_plan(repo, head, slug, contract)
    except PlanError as err:
        return None, [f"plan.yaml: {p}" for p in err.problems]
    if plan is None:
        return None, [f"{plan_path(slug)} is missing."]
    brief = repo.read(head, brief_path(slug))
    if brief is None:
        reasons.append(f"{brief_path(slug)} is missing.")
    elif brief.decode("utf-8", "replace") != render_brief(plan):
        reasons.append(f"{brief_path(slug)} is not the rendering of plan.yaml, so what the "
                       "owner reads could differ from what the gate enforces.")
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
    return plan, reasons


def evaluate_brief(repo: Repo, base: str, head: str, slug: str, approved: bool,
                   trunk: str | None = None) -> Verdict:
    """A brief pull request into a new feature branch (design section 2.4.3).

    The daemon creates feature branches, so the gate checks where one starts: with
    `trunk` given, a brief is accepted only into a branch that holds nothing the trunk
    does not. Everything that reaches the branch later goes through the gate."""
    title = f"Brief {slug}"
    if not repo.is_ancestor(base, head):
        return Verdict(State.PENDING, title, ["The branch is behind the feature branch."],
                       waiting="sync")
    if trunk is not None and not repo.is_ancestor(base, trunk):
        return failed(title, ["The feature branch holds commits that are not on the trunk, so "
                              "it is not a new feature branch."])
    try:
        contract = read_contract(repo, base)
    except ContractError as err:
        return failed(title, [f"Invalid contract: {p}" for p in err.problems])
    if contract is None:
        return failed(title, [f"The repository has no {CONTRACT_PATH}."])
    if repo.read(base, plan_path(slug)) is not None:
        return failed(title, ["This feature already has an approved plan. A change to it is a "
                              "decision, not a brief."])
    _plan, reasons = spec_problems(repo, base, head, slug, contract, "a brief")
    if reasons:
        return failed(title, reasons)
    if not approved:
        return Verdict(State.REVIEW, title, ["The brief is well formed."],
                       review_reasons=["A brief needs an approver's review on this exact commit."])
    return Verdict(State.GREEN, title, ["The brief is well formed and approved."])


def failing(outcomes: list[Outcome]) -> list[str]:
    return [f"Check `{o.check_id}` " + ("timed out." if o.timed_out else
            f"did not run: {o.error}" if o.error else "failed.")
            for o in outcomes if not o.passed]


def promoted_problems(repo: Repo, base: str, head: str, old: Plan, new: Plan) -> list[str]:
    """Whether a decision leaves each promoted check as its plan says. A check whose row
    stands stays where it is. One whose row changed or went is taken away, so that its
    component is built again and has to promote the new check, red before and green after."""
    reasons = []
    promoted = {a.final for a in old.acceptance if repo.entry_at(base, a.final) is not None}
    stands = set()
    for acceptance in new.acceptance:
        final = repo.entry_at(base, acceptance.final)
        staged = repo.entry_at(head, acceptance.staged)
        if final is None or staged is None:
            continue
        if final[1] == staged[1]:
            stands.add(acceptance.final)
        elif acceptance.final not in promoted:
            reasons.append(f"Row {acceptance.row}: `{acceptance.final}` already exists and is "
                           "not this feature's check.")
    for path in sorted(promoted):
        there = repo.entry_at(head, path) is not None
        if path in stands and not there:
            reasons.append(f"`{path}`: its row did not change, so this check may not be removed.")
        elif path not in stands and there:
            reasons.append(f"`{path}`: its row changed or went, so the promoted copy of the "
                           "check has to be removed with it.")
    return reasons


def evaluate_decision(repo: Repo, base: str, head: str, slug: str, runner_factory,
                      approved: bool, status_lookup=None) -> Verdict:
    """A decision pull request into a feature branch: a change to what the owner
    approved at Gate 1, such as an amended acceptance check (design section 2.4.3)."""
    title = f"Decision on {slug}"
    if not repo.is_ancestor(base, head):
        return Verdict(State.PENDING, title, ["The branch is behind the feature branch."],
                       waiting="sync")
    try:
        contract = read_contract(repo, base)
        if contract is None:
            return failed(title, [f"The repository has no {CONTRACT_PATH}."])
        old = read_plan(repo, base, slug, contract)
    except (ContractError, PlanError) as err:
        return failed(title, [f"Invalid contract or plan: {p}" for p in err.problems])
    if old is None:
        return failed(title, [f"No approved plan at {plan_path(slug)} on the feature branch."])
    plan, reasons = spec_problems(repo, base, head, slug, contract, "a decision",
                                  frozenset(a.final for a in old.acceptance))
    if plan is not None:
        reasons += promoted_problems(repo, base, head, old, plan)
    if reasons:
        return failed(title, reasons)
    if not approved:
        return Verdict(State.REVIEW, title, ["The decision is well formed."],
                       review_reasons=["A decision needs an approver's review on this exact "
                                       "commit."])
    runner = runner_for(repo, runner_factory, contract, base, base, head)
    outcomes = run_checks(runner, contract, repo.tree(head), ("component",), status_lookup)
    verdict = Verdict(State.GREEN, title, outcomes=outcomes, seed=runner.seed)
    bad = failing(outcomes)
    if bad:
        verdict.state, verdict.reasons = State.FAILED, bad
    else:
        verdict.reasons = ["The decision is well formed and approved, and every required "
                           "check passes with it."]
    return verdict


def evaluate_sync(repo: Repo, base: str, head: str, trunk: str, runner_factory,
                  status_lookup=None) -> Verdict:
    """A sync pull request: the trunk merged into a feature branch. The gate accepts it
    only if its tree is the merge the gate computes itself (design section 2.3.1)."""
    title = "Sync with the trunk"
    if not repo.is_ancestor(base, head):
        return Verdict(State.PENDING, title, ["The feature branch moved; the sync must be "
                                              "made again."], waiting="sync")
    if repo.is_ancestor(trunk, base):
        return failed(title, ["The feature branch already holds the trunk; there is nothing "
                              "to sync."])
    if not repo.is_ancestor(trunk, head):
        return failed(title, ["The pull request does not hold the trunk's current tip; the "
                              "sync must be made again."])
    merged = repo.merge_tree(base, trunk)
    if merged is None:
        return failed(title, ["The trunk and the feature branch conflict. The conflict needs "
                              "a builder."])
    if repo.tree(head) != merged:
        paths = [f"`{e.path}`: differs from the merge the gate computed"
                 for e in repo.diff(merged, repo.tree(head))]
        return failed(title, paths[:30])
    # Both sides were trusted, and the tree is their merge, so the result is trusted.
    try:
        contract = read_contract(repo, head)
    except ContractError as err:
        return failed(title, [f"Invalid contract: {p}" for p in err.problems])
    if contract is None:
        return failed(title, [f"The repository has no {CONTRACT_PATH}."])
    runner = runner_for(repo, runner_factory, contract, head, base, head)
    outcomes = run_checks(runner, contract, merged, ("component",), status_lookup)
    verdict = Verdict(State.GREEN, title, outcomes=outcomes, seed=runner.seed)
    bad = failing(outcomes)
    if bad:
        verdict.state, verdict.reasons = State.FAILED, bad
    else:
        verdict.reasons = ["The tree equals the merge of the trunk into the feature branch, "
                           "and every required check passes on it."]
    return verdict


def merge_records(records: list[dict], slug: str) -> dict[str, dict]:
    """The gate's record of each component it merged for a feature. One that was built again
    for a changed brief has the newest record, with what the gate saw of its other checks
    when they were promoted, and every pull request in `prs`."""
    merged: dict[str, dict] = {}
    for record in records:
        if (record.get("kind") == "component" and record.get("slug") == slug
                and record.get("merged") and record.get("state") == State.GREEN.value):
            before = merged.get(record.get("component")) or {}
            merged[record.get("component")] = {
                **record, "rows": [*(record.get("rows") or []), *(before.get("rows") or [])],
                "approved": record.get("approved") or before.get("approved"),
                "prs": [*before.get("prs", []), *([record["pr"]] if record.get("pr") else [])]}
    return merged


def evaluate_trunk(repo: Repo, base: str, head: str, runner_factory, approved: bool,
                   slug: str | None = None, status_lookup=None,
                   records: list[dict] | None = None) -> Verdict:
    """A pull request into the trunk: a finished feature (`slug` given) or a change
    the owner makes directly, such as the first contract.

    `records` are the gate's own records of earlier decisions. With them, a feature is
    accepted only if the gate merged every component and saw every promoted check fail
    before its component (design section 2.4.3)."""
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
    rows: list[RowRecord] = []
    late: list = []  # rows a feature-stage check judges, proven below
    plan = None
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
        if records is not None:
            merged = merge_records(records, slug)
            for component in plan.components:
                if component.name not in merged:
                    reasons.append(f"Component `{component.name}`: the gate has no record of "
                                   "merging it.")
            for acceptance in plan.acceptance:
                record = merged.get(acceptance.component) or {}
                seen = next((r for r in record.get("rows") or []
                             if r.get("row") == acceptance.row
                             and r.get("sha256") == acceptance.sha256), None)
                judge = contract.check(acceptance.check)
                if seen is None:
                    if acceptance.component in merged:
                        reasons.append(f"Row {acceptance.row}: the gate has no record of its "
                                       "check failing before the component.")
                elif seen["before"] in ("red", "not shown red"):
                    rows.append(RowRecord(acceptance.row, judge.id, seen["before"],
                                          seen.get("tree_before"), acceptance.sha256))
                else:
                    late.append((acceptance, judge))
            if reasons:
                return failed(title, reasons)

    runner = runner_for(repo, runner_factory, contract, trusted, base, head)
    # A row judged by a feature-stage check is proven here: red on the trunk plus the
    # check alone, green on the finished feature (design section 2.5.2).
    late_trees = []
    for acceptance, judge in late:
        blob = repo.entry_at(head, acceptance.final)[1]
        before = repo.build_tree(repo.tree(base), [("100644", blob, acceptance.final)])
        late_trees.append((acceptance, judge, before))
    late_workers = check_workers(contract, len(late_trees))
    if late_workers > 1:
        with ThreadPoolExecutor(max_workers=late_workers) as pool:
            late_outcomes = list(pool.map(lambda item: run_red(runner, item[1], item[2]),
                                          late_trees))
    else:
        late_outcomes = [run_red(runner, judge, before)
                         for _acceptance, judge, before in late_trees]
    for (acceptance, judge, before), outcome in zip(late_trees, late_outcomes, strict=True):
        if outcome.failed_cleanly:
            rows.append(RowRecord(acceptance.row, judge.id, "red", before, acceptance.sha256))
        elif outcome.passed:
            reasons.append(f"Acceptance check {acceptance.row} already passes on the trunk "
                           "without the feature, so it does not test the change.")
        else:
            reasons.append(f"Acceptance check {acceptance.row} could not be shown to fail "
                           f"before the feature: "
                           f"{'timed out' if outcome.timed_out else outcome.error}.")
    if reasons:
        return failed(title, reasons, rows=rows)

    stages = ("component", "feature") if slug else ("component",)
    outcomes = run_checks(runner, contract, repo.tree(head), stages, status_lookup)
    verdict = Verdict(State.GREEN, title, outcomes=outcomes, seed=runner.seed, rows=rows)
    bad = failing(outcomes)
    # An analysis is accepted only with its report rebuilt on the commit that would land.
    # Any other change is held to the same rule when it touches a report's output.
    if not bad and contract.report is not None and (
            (plan is not None and plan.kind == "analysis")
            or touches_report(contract, [e.path for e in repo.diff(base, head)])):
        outcome, verdict.report = rebuild_report(repo, runner, contract, repo.tree(head))
        verdict.outcomes.append(outcome)
        bad = failing([outcome])
    if bad:
        verdict.state, verdict.reasons = State.FAILED, bad
    elif slug and records is not None:
        verdict.reasons = ["Every component was merged by the gate, every promoted check was "
                           "red before its component, and every required check passes on "
                           "this commit."]
    else:
        verdict.reasons = ["Every required check passed on this commit."]
    return verdict


LANDING_NEEDED = 10
LANDING_RESETS = ("rejected", "reverted", "escaped", "problem")
# What says that work which passed was wrong. A pull request the owner closed does not:
# work is also closed because it is no longer wanted.
DEFECTS = ("reverted", "escaped", "problem")


@dataclass(frozen=True)
class Standing:
    clean: int
    needed: int = LANDING_NEEDED
    reset: dict | None = None

    @property
    def earned(self) -> bool:
        return self.clean >= self.needed


def _when(entry: dict) -> float | None:
    import calendar
    import time

    text = entry.get("at")
    if not isinstance(text, str):
        return None
    try:
        return calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%S%z")) - (
            time.strptime(text, "%Y-%m-%dT%H:%M:%S%z").tm_gmtoff or 0
        )
    except (ValueError, OverflowError):
        return None


def standing(records: list[dict], target: str | None = None,
             needed: int = LANDING_NEEDED) -> Standing:
    """Count merged acceptances after the newest reset. Never raises."""
    try:
        first: dict[object, float] = {}
        newest: tuple[float, dict] | None = None
        unreadable: dict | None = None
        for entry in records:
            if not isinstance(entry, dict):
                continue
            if target is not None and entry.get("target") != target:
                continue
            when = _when(entry)
            kind = entry.get("kind")
            if kind == "landing" and entry.get("event") in LANDING_RESETS:
                if when is None:
                    unreadable = unreadable or entry
                elif newest is None or when >= newest[0]:
                    newest = (when, entry)
            elif (kind == "acceptance" and entry.get("merged") is True
                  and entry.get("state") == "green" and when is not None):
                pr = entry.get("pr")
                if pr not in first or when < first[pr]:
                    first[pr] = when
        if unreadable is not None:
            return Standing(0, needed, unreadable)
        limit = newest[0] if newest else None
        clean = sum(1 for w in first.values() if limit is None or w > limit)
        return Standing(clean, needed, newest[1] if newest else None)
    except Exception:
        return Standing(0, needed, None)


def lands_without_owner(landing: str, plan_kind: str, record: Standing) -> bool:
    return landing == "auto" and plan_kind in ("feature", "refactor") and record.earned


# -- landing: checks -------------------------------------------------------------


def open_defect(records: list[dict], target: str | None = None) -> dict | None:
    """The newest defect the factory let through, unless the owner has approved an
    acceptance since. One whose date cannot be read stays open."""
    newest: tuple[float, dict] | None = None
    approved = float("-inf")
    for entry in records:
        if target is not None and entry.get("target") != target:
            continue
        when = _when(entry)
        if entry.get("kind") == "landing" and entry.get("event") in DEFECTS:
            if when is None:
                return entry
            if newest is None or when >= newest[0]:
                newest = (when, entry)
        elif (entry.get("kind") == "acceptance" and entry.get("merged") is True
              and entry.get("approved") and when is not None):
            approved = max(approved, when)
    return newest[1] if newest and newest[0] >= approved else None


def unreviewed_paths(changed: list[str], plan: Plan, contract: Contract, merged: dict[str, dict],
                     flagged: frozenset[str] = frozenset()) -> dict[str, str]:
    """Changed paths that the contract keeps for the owner, each with the reason, that no
    component merged on the owner's review accounts for. The gate already held each
    component to this. It is asked again because the contract, or what `factory doctor`
    says of a check, may have changed since."""
    finals = {row.final for row in plan.acceptance}
    found = {}
    for path in changed:
        if path.startswith(f"{SPECS_DIR}/") or path in finals:
            continue  # approved with the brief
        reason = contract.review_reason(path, flagged)
        if reason is None:
            continue
        names = [c.name for c in plan.components if matches_any(path, c.paths)] \
            or [c.name for c in plan.components]
        if not all((merged.get(name) or {}).get("approved") for name in names):
            found[path] = reason
    return found


def checks_holds(plan: Plan, contract: Contract, changed: list[str], rows: list[RowRecord],
                 records: list[dict], flagged: frozenset[str] = frozenset()) -> list[str]:
    """Under `landing: checks`, why a finished feature that passed every check waits for
    the owner all the same. Empty if it lands on the approval of its brief.
    `contract` is the trunk's, and `changed` every path that differs from the trunk."""
    if plan.kind not in ("feature", "refactor"):
        return ["an analysis never lands automatically"]
    holds = []
    paths = unreviewed_paths(changed, plan, contract, merge_records(records, plan.slug), flagged)
    if paths:
        path, reason = next(iter(paths.items()))
        more = f", and {len(paths) - 1} more" if len(paths) > 1 else ""
        holds.append(f"`{path}`: {reason}{more}")
    before = {row.row: row.before for row in rows}
    unproven = [a.row for a in plan.acceptance if before.get(a.row) != "red"]
    if unproven:
        holds.append(f"{', '.join(unproven)} was not shown to fail before the work"
                     if len(unproven) == 1 else
                     f"{', '.join(unproven)} were not shown to fail before the work")
    defect = open_defect(records)
    if defect is not None:
        holds.append(f"a defect got through since you last approved a landing: "
                     f"{defect.get('event')} {str(defect.get('ref'))[:12]}")
    return holds
