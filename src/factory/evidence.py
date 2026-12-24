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

from factory.brief import clip, decisions_path, fold, headline, row_label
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
    "rebuild": "the report's build writes the committed files again, each number within the "
               "stated tolerance; nothing about whether the conclusions follow",
}
# How much of a report is quoted in the pull request. GitHub allows 65,536 characters
# for the whole body.
REPORT_QUOTE_CHARS = 24_000
REPORT_TEXT_SUFFIXES = (".md", ".markdown", ".txt", ".rst")
REPORT_MARKER = "<!-- factory:evidence-report -->"
HELD = "; waiting for the owner's approval"  # ends the gate's reason for holding a feature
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


def _landing_paragraph(landing: dict, plan: Plan) -> str:
    if landing.get("mode") == "checks":
        if landing.get("alone"):
            return ("**Landing.** You approved the brief and every check passes, so the gate "
                    "lands this without asking you again: the contract on the trunk says "
                    "`landing: checks`.")
        if landing.get("held"):
            return f"**Landing.** This needs your approval: {landing['held']}."
        return ("**Landing.** Not every condition for acceptance holds, so nothing lands.")
    clean, needed = landing.get("clean", 0), landing.get("needed", 0)
    if landing.get("alone"):
        return ("**Landing.** The gate lands this without your approval: the contract on the "
                "trunk says `landing: auto`, and the record is "
                f"{clean} consecutive clean acceptances ({needed} needed).")
    if plan.kind == "analysis":
        return "**Landing.** An analysis never lands automatically; this waits for your approval."
    if landing.get("error"):
        return (f"**Landing.** The gate could not read the landing record "
                f"({landing['error']}), so this waits for your approval.")
    if clean < needed:
        text = ("**Landing.** The contract on the trunk says `landing: auto`, but the record is "
                f"{clean} clean acceptances out of the {needed} needed, so this waits for your "
                "approval.")
        reset = landing.get("reset")
        if reset:
            text += (f" The count last started again at {reset.get('at')}: "
                     f"{reset.get('event')} ({reset.get('ref')}).")
        return text
    return (f"**Landing.** The record is {clean} consecutive clean acceptances ({needed} "
            "needed), but not every condition for acceptance holds, so nothing lands.")


def measured(path: str, evidence: list[dict]) -> str:
    """The numbers the check at `path` reported, each beside its limit. The checks of
    earlier features run too, and theirs have the same row IDs, so an ID is not enough."""
    parts = []
    for item in evidence:
        # A check that takes the path from `__file__` gives it from the root down.
        if not f"/{item.get('file', '')}".endswith(f"/{path}"):
            continue
        text = f"{item.get('name') or 'value'} {_number(item['value'])}"
        if item.get("limit") is not None:
            text += f" (must be {item.get('relation') or 'within'} {_number(item['limit'])})"
        if text not in parts:
            parts.append(text)
    return "; ".join(parts[:6]) + (" ..." if len(parts) > 6 else "")


def tightest(path: str, evidence: list[dict]) -> str:
    """Of the numbers the check at `path` reported, the one nearest its limit. How many
    cases ran says least about the work, so a count is given only if there is nothing else."""
    best: tuple[float, str] | None = None
    for item in evidence:
        value, limit = item.get("value"), item.get("limit")
        relation = str(item.get("relation") or "")
        if limit is None or not f"/{item.get('file', '')}".endswith(f"/{path}"):
            continue
        over, under = (limit, value) if relation.startswith(">") else (value, limit)
        count = relation.strip("=") == "" or (relation.startswith(">")
                                              and float(value).is_integer())
        used = -1.0 if count else \
            abs(over / under) if under else float("inf") if over else 0.0
        if best is None or used > best[0]:
            best = used, f"{_number(value)} (must be {relation or 'within'} {_number(limit)})"
    return best[1] if best else ""


def card(plan: Plan, contract: Contract, outcomes: list, evidence: list[dict],
         before: dict[str, str], decisions: str, changed: list[str], deleted: list[str],
         edited: list[str], size: str) -> list[str]:
    """What the owner has got, at a glance: the report's facts without its explanations."""
    lines = [f"**{headline(plan)}**", ""] if headline(plan) else []
    odd = []
    for row in plan.acceptance:
        judge = contract.check(row.check)
        passed = next((o.passed for o in outcomes if o.check_id == judge.id), None)
        mark = {True: "\u2705", False: "\u274c", None: "\u2796 not run:"}[passed]
        number = tightest(row.final, evidence)
        lines.append(f"- {mark} {row.row}: {row_label(row)}" + (f" **{number}**" if number else ""))
        if passed and before.get(row.row) != "red":
            odd.append(f"{row.row} was not shown to fail before the work, so its pass says less")
    bad = [o.check_id for o in outcomes if not o.passed]
    lines.append(f"- \u274c Failing: {', '.join(f'`{name}`' for name in bad)}" if bad else
                 f"- \u2705 All {len(outcomes)} of the repository's checks" if outcomes else
                 "- \u2796 No check was run")
    lines.append("")
    differs = [clip(line[4:], 160) for line in decisions.splitlines() if line.startswith("### ")]
    differs += [clip(change, 160) for change in changed[:5]]
    if len(changed) > 5:
        differs.append(f"{len(changed) - 5} more, in the report")
    if differs:
        lines += ["**Not as in the brief you approved**", ""] + [f"- {d}" for d in differs] + [""]
    odd += [f"{what}: {clip(', '.join(f'`{p}`' for p in paths), 200)}" for what, paths in (
        ("Deleted", deleted), ("Changed existing tests", edited)) if paths]
    if odd:
        lines += ["**Out of the ordinary**", ""] + [f"- {line}" for line in odd] + [""]
    said = [] if differs else ["Built as in the brief."]
    said += [] if deleted or edited else ["Nothing deleted, no existing test changed."]
    return lines + [" ".join([*said, size]), ""]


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


def quote(text: str, budget: int) -> tuple[list[str], bool]:
    """A file's text as a Markdown quotation of at most `budget` characters, and whether
    it was cut. Comments are defused: the report is written by code under review, and a
    comment in it could otherwise pass for one of the gate's own markers."""
    text = text.replace("<!--", "&lt;!--").replace("\r\n", "\n").strip("\n")
    cut = len(text) > budget
    if cut:
        text = text[:budget].rsplit("\n", 1)[0]
    return [f"> {line}".rstrip() for line in text.split("\n")], cut


def report_section(repo: Repo, head: str, plan: Plan, contract: Contract,
                   rebuilt: dict | None, seed: str | None) -> list[str]:
    """What the owner is asked to judge in an analysis: the conclusions, whether the
    report came out again from its build, and the report itself."""
    spec = contract.report
    lines = ["## The report, and what only you can judge", "",
             "No check can say whether a conclusion follows from the numbers. These rows are "
             "yours to judge by reading the report below.", "",
             "| Row | What the report concludes on | Judged by |", "| --- | --- | --- |"]
    lines += [f"| {j.row} | {_cell(j.statement)} | you |" for j in plan.judgements]
    lines.append("")
    if spec is None:
        return lines + ["**The repository's contract no longer says how a report is built, so "
                        "the gate could not rebuild it.**", ""]
    if rebuilt is None:
        lines += ["**The report was not rebuilt on this commit**, because an earlier step "
                  "failed.", ""]
    elif rebuilt.get("same"):
        lines += [f"The gate deleted `{spec.output}`, ran `{spec.build}` in the clean container "
                  "with no network"
                  + (f" and the seed `{seed}`" if seed and contract.environment.seed_env else "")
                  + f", and compared what it wrote with the committed copy: "
                  f"{rebuilt.get('files', 0)} text file(s) and {rebuilt.get('numbers', 0)} "
                  f"number(s), every number within {spec.rtol:g} relative"
                  + (f" or {spec.atol:g} absolute" if spec.atol else "")
                  + f" (largest relative difference {rebuilt.get('largest', 0.0):.3g}).", ""]
        if rebuilt.get("opaque"):
            lines += ["These files are not text. They were written again, and their content "
                      "was not compared: "
                      + ", ".join(f"`{p}`" for p in rebuilt["opaque"]) + ".", ""]
        lines += ["This shows that the numbers below are the ones the code computes. It does "
                  "not show that the code computes the right thing: the acceptance rows below "
                  "speak to that, as far as they go.", ""]
    else:
        problems = rebuilt.get("problems") or ["The report's build failed; see the checks below."]
        lines += ["**The committed report is not what its build writes.**", ""]
        lines += [f"- {problem}" for problem in problems[:20]] + [""]

    files = {path: sha for path, (_mode, sha) in sorted(repo.files(head).items())
             if spec.holds(path)}
    texts = [p for p in files if p.lower().endswith(REPORT_TEXT_SUFFIXES)]
    others = [p for p in files if p not in texts]
    budget = REPORT_QUOTE_CHARS
    for path in texts:
        lines += [f"### `{path}`", ""]
        if budget <= 0:
            lines += ["Not quoted here for length. Read it in the pull request's files.", ""]
            continue
        quoted, cut = quote(repo.blob(files[path]).decode("utf-8", "replace"), budget)
        budget -= sum(len(line) for line in quoted)
        lines += quoted + [""]
        if cut:
            lines += ["The rest is not quoted here for length. Read it in the pull request's "
                      "files.", ""]
    if others:
        lines += ["Also part of the report, in the pull request's files: "
                  + ", ".join(f"`{p}`" for p in others) + ".", ""]
    if not files:
        lines += [f"**Nothing is committed under `{spec.output}`.**", ""]
    return lines


def report(repo: Repo, base: str, head: str, plan: Plan, contract: Contract, *, state: str,
           reasons: list[str], outcomes: list, rows: list, seed: str | None,
           merged: dict[str, dict], samples: list[Sample], rebuilt: dict | None = None,
           archive: str | None = None, landing: dict | None = None) -> str:
    """The body of an acceptance pull request.

    `outcomes` and `rows` come from the gate's evaluation of `head`; `merged` is the
    gate's record of each component it merged; `samples` are the sampled pull requests
    with the text their builders wrote. `rebuilt` is what the report's rebuild found,
    for an analysis. `archive` is where the audit archive for this decision is kept."""
    evidence = [item for outcome in outcomes for item in outcome.evidence]
    before = {row.row: row.before for row in rows}
    lines = [REPORT_MARKER, f"# Evidence report: {plan.title or plan.slug}", ""]
    origin = f"Request #{plan.request}. " if plan.request else ""
    verdict = {"green": "Every condition for acceptance holds.",
               "failed": "**Not ready to accept.**", "pending": "Not ready yet."}.get(state, state)
    auto = bool(landing) and landing.get("mode") in ("auto", "checks")
    alone = auto and bool(landing.get("alone"))
    approving = ("" if alone else " Approving this pull request accepts the "
                 + ("analysis and its report" if plan.kind == "analysis" else "feature")
                 + "; the gate then merges it.")
    lines += [f"{origin}Feature `{plan.slug}` at commit `{head[:10]}`. {verdict}" + approving, ""]
    if state != "green":
        lines += [f"- {reason}" for reason in reasons] + [""]
    if auto:
        lines += [_landing_paragraph(landing, plan), ""]

    decided = (repo.read(head, decisions_path(plan.slug)) or b"").decode("utf-8", "replace")
    changed = amendments(first_plan(repo, head, plan.slug, contract), plan)
    entries = [e for e in repo.diff(base, head) if not e.path.startswith("specs/")]
    counts = repo.changed_lines(base, head)
    deleted = [e.path for e in entries if e.deleted]
    edited = [e.path for e in entries if e.status == "M" and contract.is_test(e.path)]
    source = sum(counts.get(e.path, 0) for e in entries if not contract.is_test(e.path))
    tests = sum(counts.get(e.path, 0) for e in entries if contract.is_test(e.path))
    size = f"{len(entries)} files: {source} changed lines outside tests and {tests} in tests."
    lines += card(plan, contract, outcomes, evidence, before, decided, changed, deleted, edited,
                  size)
    if plan.kind == "analysis":  # never folded: it is what the owner is here to judge
        lines += report_section(repo, head, plan, contract, rebuilt, seed)

    top, lines = lines, ["## Acceptance rows", ""]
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
            numbers = measured(row.final, evidence)
            lines.append(
                f"| {row.row} | {_cell(row.statement)} | {row.kind} | {_cell(row.threshold)} | "
                f"{result}{': ' + _cell(numbers) if numbers else ''} | "
                f"{before.get(row.row, 'no record')} | `{judge.id}` ({judge.kind}) |")
        lines += ["", "What a pass means, by the kind of check that judged the row:", ""]
        lines += [f"- `{kind}`: {KIND_MEANING[kind]}." for kind in sorted(kinds)]
        unmeasured = [row.row for row in plan.acceptance if not measured(row.final, evidence)]
        if unmeasured:
            lines += ["", f"No number was reported for {', '.join(unmeasured)}: the check "
                      "passes or fails without stating a measurement."]
    elif plan.kind == "refactor":
        lines += ["A refactor has no new check to pass. Its rule is that every existing check "
                  "stays green, which the table below shows, and that no existing test changed "
                  "outside the approved blast radius, which the gate enforced on every "
                  "component."]
    elif plan.kind == "analysis":
        lines += ["No row of this analysis is checked by a test. What the gate checked is the "
                  "report's rebuild, above."]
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
    if decided:
        # The file's own title is dropped; its entries are headed "### D1: ...".
        lines += [line for line in decided.strip().splitlines()
                  if not line.startswith("# ")] + [""]
    if changed:
        lines += ["Against the brief approved at Gate 1:", ""] + [f"- {c}" for c in changed] + [""]
    if not decided and not changed:
        lines += ["None. The acceptance rows and their checks are as approved at Gate 1.", ""]

    lines += ["## What changed in the repository", ""]
    lines += [size, "", f"- Deleted: {', '.join(f'`{p}`' for p in deleted) or 'nothing'}",
              f"- Existing tests changed: {', '.join(f'`{p}`' for p in edited) or 'none'}"]
    reviewed = sorted(name for name, record in merged.items() if record.get("approved"))
    lines += [f"- Merged on the owner's review, not on the checks alone: "
              f"{', '.join(f'`{name}`' for name in reviewed) or 'none'}", ""]

    lines += ["## Components", "", "| Component | Pull request | Rows |", "| --- | --- | --- |"]
    for component in plan.components:
        record = merged.get(component.name) or {}
        number = ", ".join(f"#{pr}" for pr in record.get("prs") or []) or "no record"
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
    if archive:
        lines += ["## Traceability", "",
                  "This repository keeps an audit archive. This report, the whole output of "
                  "every check above, the identity of the container image, the tool versions, "
                  "the seed and the data hashes for this decision are kept on the factory's "
                  f"machine under `{archive}`. `factory audit` lists the archive and checks it "
                  "against its own hashes.", ""]
    return "\n".join([*top, fold("The whole evidence report", "\n".join(lines))])
