"""The evidence report the owner accepts a feature from (design section 2.5.1).

It is assembled by code from the gate's own records and from the commit being
accepted, so it cannot drift from what ran. No model writes any part of it. The one
piece of agent text it quotes, a builder's summary of a sampled pull request, is
marked as such.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass

from factory.brief import decisions_path
from factory.contract import Contract
from factory.git import Repo
from factory.plan import Plan, PlanError, load_plan, plan_path

# What a pass means, by kind of check (design section 2.4.4). The report names the
# kind behind every row and never says "verified" alone.
KIND_MEANING = {
    "static": "some classes of error are absent; nothing about behaviour",
    "test": "the listed examples behave as written",
    "property": "the property held on the generated inputs; as good as the generators",
    "numeric": "agreement within the stated tolerance on the stated cases; nothing outside them",
    "proof": "the code meets the written specification, given the specification, solver "
             "and compiler",
    "mutation": "the tests detect most seeded faults",
}
REPORT_MARKER = "<!-- factory:evidence-report -->"
SAMPLE_ANSWERS = ("fine", "problem", "not looked")
_SAMPLE = re.compile(r"- \[([ xX])\] (fine|problem|not looked) <!-- factory:sample pr=(\d+) -->")


@dataclass(frozen=True)
class Sample:
    """A component pull request picked for the owner's spot check."""

    component: str
    pr: int
    summary: str  # the builder's own words


def _cell(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "\\|") or "-"


def _number(value) -> str:
    if isinstance(value, int) or (isinstance(value, float) and value.is_integer()
                                  and abs(value) < 1e6):
        return str(int(value))
    return f"{value:.4g}"


def measured(row: str, evidence: list[dict]) -> str:
    """The numbers a row's check reported, each beside its limit."""
    parts = []
    for item in evidence:
        if item.get("row") != row:
            continue
        text = f"{item.get('name') or 'value'} {_number(item['value'])}"
        if item.get("limit") is not None:
            text += f" (must be {item.get('relation') or 'within'} {_number(item['limit'])})"
        if text not in parts:
            parts.append(text)
    return "; ".join(parts[:6]) + (" ..." if len(parts) > 6 else "")


def first_plan(repo: Repo, head: str, slug: str, contract: Contract) -> Plan | None:
    """The plan as it was approved at Gate 1: the commit that added `plan.yaml`."""
    out = repo.text("log", "--diff-filter=A", "--format=%H", "--first-parent", "-m", head, "--",
                    plan_path(slug)).split()
    if not out:
        out = repo.text("log", "--diff-filter=A", "--format=%H", head, "--",
                        plan_path(slug)).split()
    if not out:
        return None
    try:
        return load_plan(repo.read(out[-1], plan_path(slug)), slug, contract)
    except PlanError:
        return None


def amendments(first: Plan | None, plan: Plan) -> list[str]:
    """How the acceptance rows differ from what was approved at Gate 1."""
    if first is None:
        return []
    changes = []
    before = {row.row: row for row in first.acceptance}
    for row in plan.acceptance:
        old = before.pop(row.row, None)
        if old is None:
            changes.append(f"Row {row.row} was added: {_cell(row.statement)}")
            continue
        if old.statement != row.statement:
            changes.append(f"Row {row.row} statement: \"{_cell(old.statement)}\" became "
                           f"\"{_cell(row.statement)}\"")
        if old.threshold != row.threshold:
            changes.append(f"Row {row.row} threshold: {_cell(old.threshold)} became "
                           f"{_cell(row.threshold)}")
        if old.sha256 != row.sha256:
            changes.append(f"Row {row.row}: its check was amended")
    changes += [f"Row {row} was removed" for row in before]
    return changes


def pick_samples(head: str, merged: dict[str, dict], count: int = 2) -> list[tuple[str, int]]:
    """Component pull requests for the spot check. The choice is random but fixed for
    a commit, so reporting twice on the same commit asks about the same two."""
    candidates = sorted((name, record["pr"]) for name, record in merged.items()
                        if record.get("pr"))
    return random.Random(head).sample(candidates, min(count, len(candidates)))


def carry_ticks(old_body: str, new_body: str) -> str:
    """Keep the boxes the owner ticked when the report is written again."""
    ticked = {(answer, pr) for mark, answer, pr in _SAMPLE.findall(old_body or "")
              if mark.strip()}
    return _SAMPLE.sub(
        lambda m: f"- [{'x' if (m.group(2), m.group(3)) in ticked else ' '}] {m.group(2)} "
                  f"<!-- factory:sample pr={m.group(3)} -->", new_body)


def sample_answers(body: str) -> dict[int, str]:
    """What the owner ticked for each sampled pull request. `problem` wins over `fine`."""
    answers: dict[int, str] = {}
    for mark, answer, pr in _SAMPLE.findall(body or ""):
        if mark.strip() and (answers.get(int(pr)) != "problem"):
            answers[int(pr)] = answer
    return answers


def report(repo: Repo, base: str, head: str, plan: Plan, contract: Contract, *, state: str,
           reasons: list[str], outcomes: list, rows: list, seed: str | None,
           merged: dict[str, dict], samples: list[Sample]) -> str:
    """The body of an acceptance pull request.

    `outcomes` and `rows` come from the gate's evaluation of `head`; `merged` is the
    gate's record of each component it merged; `samples` are the sampled pull requests
    with the text their builders wrote."""
    evidence = [item for outcome in outcomes for item in outcome.evidence]
    before = {row.row: row.before for row in rows}
    lines = [REPORT_MARKER, f"# Evidence report: {plan.title or plan.slug}", ""]
    origin = f"Request #{plan.request}. " if plan.request else ""
    verdict = {"green": "Every condition for acceptance holds.",
               "failed": "**Not ready to accept.**", "pending": "Not ready yet."}.get(state, state)
    lines += [f"{origin}Feature `{plan.slug}` at commit `{head[:10]}`. {verdict}", "",
              "This report is assembled by the gate from its own records and from the checks "
              "it just ran on this commit. Approving this pull request accepts the feature; "
              "the gate then merges it.", ""]
    if state != "green":
        lines += [f"- {reason}" for reason in reasons] + [""]

    lines += ["## Acceptance rows", ""]
    if plan.acceptance:
        lines += ["| Row | What was approved | Kind | Threshold | Measured on this commit | "
                  "Before its component | Judged by |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        kinds = set()
        for row in plan.acceptance:
            judge = contract.check(row.check)
            kinds.add(judge.kind)
            passed = next((o.passed for o in outcomes if o.check_id == judge.id), None)
            result = {True: "passes", False: "**fails**", None: "not run"}[passed]
            numbers = measured(row.row, evidence)
            lines.append(
                f"| {row.row} | {_cell(row.statement)} | {row.kind} | {_cell(row.threshold)} | "
                f"{result}{': ' + _cell(numbers) if numbers else ''} | "
                f"{before.get(row.row, 'no record')} | `{judge.id}` ({judge.kind}) |")
        lines += ["", "What a pass means, by the kind of check that judged the row:", ""]
        lines += [f"- `{kind}`: {KIND_MEANING[kind]}." for kind in sorted(kinds)]
        unmeasured = [row.row for row in plan.acceptance if not measured(row.row, evidence)]
        if unmeasured:
            lines += ["", f"No number was reported for {', '.join(unmeasured)}: the check "
                      "passes or fails without stating a measurement."]
    elif plan.kind == "refactor":
        lines += ["A refactor has no new check to pass. Its rule is that every existing check "
                  "stays green, which the table below shows, and that no existing test changed "
                  "outside the approved blast radius, which the gate enforced on every "
                  "component."]
    else:
        lines += ["No acceptance rows."]
    lines.append("")

    lines += ["## Checks on this commit", "", "| Check | Kind | Result | Time |",
              "| --- | --- | --- | --- |"]
    for outcome in outcomes:
        result = "pass" if outcome.passed else "timed out" if outcome.timed_out else \
            "not run" if outcome.error else f"fail (exit {outcome.exit_code})"
        lines.append(f"| `{outcome.check_id}` | {outcome.kind} | {result} | "
                     f"{outcome.seconds:.0f}s |")
    if not outcomes:
        lines.append("| - | - | not run | - |")
    if seed is not None and contract.environment.seed_env:
        lines += ["", f"Seed for this run: `{seed}`."]
    lines.append("")

    lines += ["## Decisions and changes to what was approved", ""]
    decisions = repo.read(head, decisions_path(plan.slug))
    changed = amendments(first_plan(repo, head, plan.slug, contract), plan)
    if decisions:
        # The file's own title is dropped; its entries are headed "### D1: ...".
        lines += [line for line in decisions.decode("utf-8", "replace").strip().splitlines()
                  if not line.startswith("# ")] + [""]
    if changed:
        lines += ["Against the brief approved at Gate 1:", ""] + [f"- {c}" for c in changed] + [""]
    if not decisions and not changed:
        lines += ["None. The acceptance rows and their checks are as approved at Gate 1.", ""]

    lines += ["## What changed in the repository", ""]
    entries = [e for e in repo.diff(base, head) if not e.path.startswith("specs/")]
    counts = repo.changed_lines(base, head)
    deleted = [e.path for e in entries if e.deleted]
    source = sum(counts.get(e.path, 0) for e in entries if not contract.is_test(e.path))
    tests = sum(counts.get(e.path, 0) for e in entries if contract.is_test(e.path))
    edited = [e.path for e in entries if e.status == "M" and contract.is_test(e.path)]
    lines += [f"{len(entries)} files: {source} changed lines outside tests and {tests} in tests.",
              "", f"- Deleted: {', '.join(f'`{p}`' for p in deleted) or 'nothing'}",
              f"- Existing tests changed: {', '.join(f'`{p}`' for p in edited) or 'none'}"]
    reviewed = sorted(name for name, record in merged.items() if record.get("approved"))
    lines += [f"- Merged on the owner's review, not on the checks alone: "
              f"{', '.join(f'`{name}`' for name in reviewed) or 'none'}", ""]

    lines += ["## Components", "", "| Component | Pull request | Rows |", "| --- | --- | --- |"]
    for component in plan.components:
        record = merged.get(component.name) or {}
        number = f"#{record['pr']}" if record.get("pr") else "no record"
        lines.append(f"| {component.name} | {number} | {', '.join(component.rows) or '-'} |")
    lines.append("")

    if samples:
        lines += ["## Spot check", "",
                  "These component pull requests were picked at random. Tick one box for each "
                  "if you look at it. `problem` opens an issue; nothing waits on your answer.",
                  ""]
        for sample in samples:
            summary = [line.strip() for line in sample.summary.strip().splitlines()
                       if line.strip()][:5]
            lines += [f"**#{sample.pr}, component `{sample.component}`.** Its builder wrote:", ""]
            lines += [f"> {line[:300]}" for line in summary] or ["> (no summary)"]
            lines.append("")
            lines += [f"- [ ] {answer} <!-- factory:sample pr={sample.pr} -->"
                      for answer in SAMPLE_ANSWERS]
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"
