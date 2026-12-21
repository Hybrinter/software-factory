"""`factory doctor`: what a repository's checks really cover (design section 2.4.1).

It runs every check on a clean copy of the trusted branch and flags three things:
a check that fails there; a behavioural check that still passes when the paths it
claims to cover are deleted; and a repository whose per-component checks are all
static. A flagged check counts for nothing in `automerge` until it is fixed.

It also hashes each data directory the contract names, in full, and builds the
committed report again to see that it still comes out the same.
"""

from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from factory import data as datadirs
from factory.contract import CONTRACT_PATH, Contract, ContractError, load_contract
from factory.gate import rebuild_report
from factory.git import Repo
from factory.globs import matches_any
from factory.runner import check_workers, run_red


@dataclass
class CheckAudit:
    check_id: str
    kind: str
    stage: str
    passes: bool | None = None  # on the trusted branch as it is
    hollow: bool | None = None  # still passes with its covered paths deleted
    note: str = ""

    @property
    def flagged(self) -> bool:
        return self.passes is False or self.hollow is True


@dataclass
class Report:
    problems: list[str] = field(default_factory=list)
    checks: list[CheckAudit] = field(default_factory=list)
    all_static: bool = False
    automerge_files: int = 0
    review: Counter = field(default_factory=Counter)  # reason -> number of files
    review_examples: dict[str, str] = field(default_factory=dict)
    weak_rules: list[str] = field(default_factory=list)
    data: list[str] = field(default_factory=list)  # one line per data directory
    data_problems: list[str] = field(default_factory=list)
    rebuild: str = ""  # what building the report again showed
    rebuild_failed: bool = False

    @property
    def flagged(self) -> list[str]:
        return [c.check_id for c in self.checks if c.flagged]

    @property
    def healthy(self) -> bool:
        return not (self.problems or self.flagged or self.all_static or self.data_problems
                    or self.rebuild_failed)

    def text(self) -> str:
        if self.problems:
            return "The contract is not valid:\n" + "\n".join(f"  - {p}" for p in self.problems)
        lines = []
        if self.data or self.data_problems:
            lines += ["Data"] + [f"  {line}" for line in self.data]
            lines += [f"  FLAGGED: {problem}" for problem in self.data_problems]
            if self.data_problems:
                return "\n".join(lines + ["", "No check was run: every check would see the "
                                          "wrong data, or none."])
            lines.append("")
        lines.append("Checks")
        for check in self.checks:
            if check.passes is None:
                state = "not run"
            elif not check.passes:
                state = "FLAGGED: fails on the trusted branch"
            elif check.hollow:
                state = "FLAGGED: still passes with its covered paths deleted"
            else:
                state = "ok"
            note = f" ({check.note})" if check.note else ""
            lines.append(f"  {check.check_id:14} {check.kind:9} {check.stage:10} {state}{note}")
        if self.all_static:
            lines.append("  FLAGGED: every per-component check is static; nothing tests behaviour")
        if self.rebuild:
            lines += ["", "Report", f"  {'FLAGGED: ' if self.rebuild_failed else ''}"
                      + self.rebuild.replace("\n", "\n  ")]
        lines += ["", "Coverage", f"  {self.automerge_files} files can merge without review"]
        for reason, count in self.review.most_common():
            lines.append(f"  {count} files wait for review: {reason} "
                         f"(for example {self.review_examples[reason]})")
        if self.weak_rules:
            lines += ["", "Paths that auto-merge on static and test checks alone, with no "
                      "property, numeric or proof check:"]
            lines += [f"  {rule}" for rule in self.weak_rules]
        if self.flagged:
            lines += ["", "Flagged checks count for nothing in automerge until fixed: "
                      + ", ".join(self.flagged)]
        return "\n".join(lines)


def deletion_set(contract: Contract, check, files: list[str]) -> list[str]:
    """The files to delete to see whether a check depends on what it covers: the
    covered files that are not tests, or all of them if it covers only tests."""
    covered = [f for f in files if matches_any(f, check.covers)]
    subject = [f for f in covered if not contract.is_test(f)]
    return subject or covered


def audit(repo: Repo, treeish: str, runner_factory, stages: tuple[str, ...] = ("component",),
          data_root: Path | None = None) -> Report:
    """`data_root` is where this machine keeps the repository's data directories. A
    contract that names data cannot be audited without it."""
    report = Report()
    raw = repo.read(treeish, CONTRACT_PATH)
    if raw is None:
        report.problems.append(f"The repository has no {CONTRACT_PATH}.")
        return report
    try:
        contract = load_contract(raw)
    except ContractError as err:
        report.problems = err.problems
        return report

    tree = repo.tree(treeish)
    files = sorted(repo.files(tree))
    for mount in contract.environment.data:
        if data_root is None:
            report.data_problems.append(f"`{mount.path}`: no data directory is set for this "
                                        "repository")
            continue
        # Hashed in full here, whatever the gate's cache of earlier hashes says.
        wrong = datadirs.problem(data_root / mount.path, mount.sha256)
        if wrong:
            report.data_problems.append(wrong)
        else:
            report.data.append(f"{mount.path:24} ok: {data_root / mount.path} holds what the "
                               "contract states")
    if report.data_problems:
        return report
    runner = runner_factory(contract, treeish)

    runnable = []
    for check in contract.checks:
        entry = CheckAudit(check.id, check.kind, check.stage)
        report.checks.append(entry)
        if check.status is not None:
            entry.note = "reported by an external status; the gate cannot run it"
            continue
        if check.stage not in stages:
            entry.note = "not run at this stage; use --all-stages"
            continue
        runnable.append((check, entry))

    pass_workers = check_workers(contract, len(runnable))
    outcomes: dict[str, object] = {}
    if pass_workers > 1:
        with ThreadPoolExecutor(max_workers=pass_workers) as pool:
            futs = {check.id: pool.submit(runner.run, check, tree) for check, _entry in runnable}
            for check_id, fut in futs.items():
                outcomes[check_id] = fut.result()
    else:
        for check, _entry in runnable:
            outcomes[check.id] = runner.run(check, tree)

    hollow_tasks: list[tuple[object, CheckAudit, str]] = []
    for check, entry in runnable:
        outcome = outcomes[check.id]
        entry.passes = outcome.passed
        if not outcome.passed:
            entry.note = ("timed out" if outcome.timed_out else outcome.error
                          or f"exit {outcome.exit_code}")
            continue
        if not check.behavioural:
            continue  # a linter rightly passes on deleted files
        doomed = deletion_set(contract, check, files)
        if not doomed:
            entry.hollow, entry.note = True, "its 'covers' matches no file"
            continue
        hollow_tasks.append((check, entry, repo.build_tree(tree, list(doomed))))

    component = contract.component_checks()
    report.all_static = bool(component) and all(c.kind == "static" for c in component)

    need_rebuild = contract.report is not None and any(
        contract.report.holds(path) for path in files)
    phase2_workers = check_workers(contract, len(hollow_tasks) + int(need_rebuild))
    rebuild_result = None
    if phase2_workers > 1:
        with ThreadPoolExecutor(max_workers=phase2_workers) as pool:
            rebuild_fut = pool.submit(rebuild_report, repo, runner, contract, tree) \
                if need_rebuild else None
            hollow_futs = {entry.check_id: pool.submit(run_red, runner, check, without)
                           for check, entry, without in hollow_tasks}
            if rebuild_fut is not None:
                rebuild_result = rebuild_fut.result()
            for _check, entry, _without in hollow_tasks:
                entry.hollow = hollow_futs[entry.check_id].result().passed
    else:
        for check, entry, without in hollow_tasks:
            entry.hollow = run_red(runner, check, without).passed
        if need_rebuild:
            rebuild_result = rebuild_report(repo, runner, contract, tree)

    if contract.report is not None:
        if need_rebuild and rebuild_result is not None:
            outcome, _shown = rebuild_result
            report.rebuild_failed = not outcome.passed
            report.rebuild = (f"`{contract.report.build}`: " + (
                outcome.tail.strip() if outcome.passed or outcome.failed_cleanly
                else "timed out" if outcome.timed_out
                else outcome.error or f"exit {outcome.exit_code}"))
        else:
            report.rebuild = (f"nothing is committed under `{contract.report.output}` yet, so "
                              "there is no report to build again")

    flagged = frozenset(report.flagged)
    for path in files:
        reason = contract.review_reason(path, flagged)
        if reason is None:
            report.automerge_files += 1
        else:
            report.review[reason] += 1
            report.review_examples.setdefault(reason, path)
    for rule in contract.automerge:
        if not rule.owner_only and set(rule.needs) <= {"static", "test"}:
            report.weak_rules.append(f"{', '.join(rule.paths)} (needs {', '.join(rule.needs)})")
    return report
