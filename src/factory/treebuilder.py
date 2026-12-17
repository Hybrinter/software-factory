"""How the gate assembles the tree it checks (design section 2.4.2).

The gate does not inspect a pull request for things to reject. It starts from the
trusted branch and copies across only the changes it accepts. Anything it did not
accept is absent from the built tree, so the built tree differs from the pull
request's tree and the pull request stops. What is checked is exactly what merges.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from factory.contract import Contract
from factory.git import Entry, Repo
from factory.globs import matches_any
from factory.plan import AcceptanceFile, Component, Plan

APPROVED_FILE_MODE = "100644"


@dataclass(frozen=True)
class Rejection:
    path: str
    reason: str


@dataclass(frozen=True)
class Promotion:
    """An acceptance check this pull request moves to its final path."""

    acceptance: AcceptanceFile
    blob: str


@dataclass
class BuildResult:
    base_tree: str
    head_tree: str
    built_tree: str
    applied: list[Entry] = field(default_factory=list)
    rejected: list[Rejection] = field(default_factory=list)
    promoted: list[Promotion] = field(default_factory=list)
    mismatched: list[Rejection] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def equal(self) -> bool:
        return not self.problems and self.built_tree == self.head_tree


def admit(entry: Entry, contract: Contract, plan: Plan, component: Component,
          protected_finals: frozenset[str], approved: bool) -> str | None:
    """Why an entry is not applied, or None if it is.

    This is an accept-list. A change is applied only if it is a regular file and one
    of the four cases in the design holds."""
    if not entry.regular:
        return f"not a regular file (mode {entry.new_mode})"
    if approved:
        return None  # an approver reviewed this exact commit
    path = entry.path
    if contract.is_protected(path) or path in protected_finals:
        return "protected file; it needs an approver's review on this exact commit"
    if contract.is_test(path):
        if not entry.existed:
            return None  # a new test file, anywhere under the contract's test paths
        if plan.may_change_test(path):
            return None  # an existing test the approved blast radius lists
        return "existing test that the approved blast radius does not list"
    if matches_any(path, component.paths):
        return None
    return f"outside the declared paths of component '{component.name}'"


def promotions(repo: Repo, base: str, plan: Plan, component: Component,
               problems: list[str]) -> list[Promotion]:
    """The approved acceptance files this component must promote, taken from the
    trusted branch. A file already at its final path was promoted earlier."""
    result = []
    for acceptance in plan.promoted_by(component.name):
        staged = repo.entry_at(base, acceptance.staged)
        if staged is None:
            problems.append(f"{acceptance.row}: staged check {acceptance.staged} is missing "
                            "from the trusted branch")
            continue
        digest = hashlib.sha256(repo.blob(staged[1])).hexdigest()
        if digest != acceptance.sha256:
            problems.append(f"{acceptance.row}: staged check does not match the hash in plan.yaml")
            continue
        current = repo.entry_at(base, acceptance.final)
        if current == (APPROVED_FILE_MODE, staged[1]):
            continue
        result.append(Promotion(acceptance, staged[1]))
    return result


def build(repo: Repo, base: str, head: str, contract: Contract, plan: Plan,
          component: Component, protected_finals: frozenset[str],
          approved: bool = False) -> BuildResult:
    """Overlay the allowed changes of `head` onto `base` and compare with `head`.

    `base` is the tip of the trusted branch and must be an ancestor of `head`; the
    caller checks that, because a pull request that is behind is pending, not failed.
    `protected_finals` are the final paths of every acceptance check any plan on the
    trusted branch declares."""
    result = BuildResult(base_tree=repo.tree(base), head_tree=repo.tree(head), built_tree="")
    changes: list[tuple[str, str, str] | str] = []

    for entry in repo.diff(base, head):
        reason = admit(entry, contract, plan, component, protected_finals, approved)
        if reason:
            result.rejected.append(Rejection(entry.path, reason))
        else:
            result.applied.append(entry)
            changes.append(entry.path if entry.deleted
                           else (entry.new_mode, entry.new_sha, entry.path))

    # Acceptance checks come from the approved copy, never from the pull request.
    result.promoted = promotions(repo, base, plan, component, result.problems)
    for promotion in result.promoted:
        changes.append((APPROVED_FILE_MODE, promotion.blob, promotion.acceptance.final))

    result.built_tree = repo.build_tree(result.base_tree, changes)

    if result.built_tree != result.head_tree:
        reasons = {r.path: r.reason for r in result.rejected}
        finals = {p.acceptance.final: p.acceptance.row for p in result.promoted}
        for entry in repo.diff(result.built_tree, result.head_tree):
            if entry.path in finals:
                reason = (f"acceptance check {finals[entry.path]} must be a byte-identical "
                          "copy of the approved file")
            elif entry.path in reasons:
                reason = reasons[entry.path]
            else:
                reason = "differs from the tree the gate built"
            result.mismatched.append(Rejection(entry.path, reason))
    # A rejected entry that the built tree reproduces anyway did no harm: the pull
    # request's copy of a promoted acceptance check, when it is byte-identical.
    differing = {m.path for m in result.mismatched}
    result.rejected = [r for r in result.rejected if r.path in differing]
    return result
