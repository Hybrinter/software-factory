"""The brief the owner approves at Gate 1 (design section 2.2).

`plan.yaml` is the machine form of a feature's plan and `brief.md` is the same content
for a person. The brief is not written by hand or by a model: it is rendered from the
plan by this module, and the gate refuses a brief pull request whose `brief.md` is not
exactly that rendering. What the owner approves is therefore what the gate enforces.
The pull request shows it folded, under a card made from the same plan for a quick look.
"""

from __future__ import annotations

import hashlib

import yaml

from factory.contract import Contract
from factory.plan import STAGED_SUFFIX, Plan, acceptance_dir

BRIEF_NAME = "brief.md"
DECISIONS_NAME = "decisions.md"
CARD_CHOICES = 3  # choices the card shows; the plan's questions always, then assumptions


def brief_path(slug: str) -> str:
    return f"specs/{slug}/{BRIEF_NAME}"


def decisions_path(slug: str) -> str:
    return f"specs/{slug}/{DECISIONS_NAME}"


def _cell(text: str) -> str:
    """Text made safe for one cell of a Markdown table."""
    return " ".join(str(text).split()).replace("|", "\\|") or "-"


def clip(text, limit: int) -> str:
    """Text on one line and at most `limit` characters, cut between words."""
    line = " ".join(str(text or "").split())
    return line if len(line) <= limit else line[:limit].rsplit(" ", 1)[0].rstrip(" ,;:.") + " ..."


def fold(title: str, text: str) -> str:
    """Text the owner opens only if they want it."""
    text = text.strip("\n").replace("</details>", "&lt;/details&gt;")
    return f"<details>\n<summary><b>{title}</b></summary>\n\n{text}\n\n</details>\n"


def _code_list(items) -> str:
    return ", ".join(f"`{item}`" for item in items) or "nothing"


def headline(plan: Plan) -> str:
    """What the owner gets, in a sentence: the planner's, or how its summary starts."""
    return clip(plan.headline or plan.summary.strip().split("\n\n")[0], 240)


def row_label(row) -> str:
    return clip(row.short or row.statement, 100)


def render_card(plan: Plan, contract: Contract) -> str:
    """The brief as the owner decides on it: what they get, what will be true, what was
    chosen for them and what is out of the ordinary. The brief itself goes below it."""
    lines = [f"**{headline(plan)}**", ""] if headline(plan) else []
    if plan.acceptance:
        lines += ["**Done means**", ""]
        lines += [f"- {row.row}: {row_label(row)}" for row in plan.acceptance] + [""]
    elif plan.kind == "refactor":
        lines += ["**Done means** every existing check still passes, and nothing behaves "
                  "differently.", ""]
    if plan.judgements:
        lines += ["**You will judge**", ""]
        lines += [f"- {j.row}: {clip(j.statement, 140)}" for j in plan.judgements] + [""]

    chosen = [f"{clip(q.question, 140)} **{clip(q.default, 100).rstrip('.')}**"
              for q in plan.questions]
    left = plan.assumptions[max(0, CARD_CHOICES - len(chosen)):]
    chosen += [clip(a, 160) for a in plan.assumptions[:len(plan.assumptions) - len(left)]]
    if chosen:
        lines += ["**Chosen for you.** Comment to change one.", ""]
        lines += [f"- {line}" for line in chosen]
        lines += [f"- {len(left)} smaller one(s) under Assumptions below"] if left else []
        lines.append("")

    odd = [f"The check for {row.row} differs from the row: {clip(row.gap, 160)}"
           for row in plan.acceptance if row.gap.strip()]
    odd += [f"{what}: {clip(_code_list(items), 200)}" for what, items in (
        ("Deletes or rewrites", plan.blast.deleted),
        ("Adds a dependency", plan.blast.dependencies),
        ("Changes existing tests", plan.changed_tests)) if items]
    again: dict[str, list[str]] = {}
    for path in dict.fromkeys(p for c in plan.components for p in c.paths):
        # A pattern may hold paths of both sorts, so nothing is said of one.
        reason = None if any(mark in path for mark in "*?[{") else contract.review_reason(path)
        if reason:
            again.setdefault(reason, []).append(path)
    odd += [f"Needs your approval again once built, {clip(_code_list(paths), 200)}: {reason}"
            for reason, paths in again.items()]
    if odd:
        lines += ["**Out of the ordinary**", ""] + [f"- {line}" for line in odd] + [""]
    else:
        lines += ["Nothing is deleted, no dependency is added and no existing test changes.", ""]
    return "\n".join(lines)


def render_brief(plan: Plan) -> str:
    """`brief.md` for a plan. Deterministic: the same plan always gives the same text."""
    lines = [f"# Brief: {plan.title or plan.slug}", ""]
    origin = f"Request #{plan.request}. " if plan.request else ""
    lines += [f"{origin}Kind: {plan.kind}.", ""]
    if plan.summary.strip():
        lines += [plan.summary.strip(), ""]

    lines += ["## Acceptance", ""]
    if plan.acceptance:
        lines += ["Each row is something that will be true when the work is done. Approving this "
                  "pull request approves the rows, their numbers and the checks that encode "
                  "them. The last column is what a second model, shown only the check's code, "
                  "says the check asserts.", "",
                  "| ID | Statement | Kind | Threshold and where it comes from | "
                  "What the check asserts |", "| --- | --- | --- | --- | --- |"]
        for row in plan.acceptance:
            threshold = _cell(row.threshold)
            if row.source.strip():
                threshold += f" ({_cell(row.source)})"
            lines.append(f"| {row.row} | {_cell(row.statement)} | {row.kind} | {threshold} | "
                         f"{_cell(row.asserts)} |")
        gaps = [row for row in plan.acceptance if row.gap.strip()]
        if gaps:
            lines += ["", "**Known gaps.** These checks do not say the same thing as their "
                      "rows. Approving the brief accepts the difference.", ""]
            lines += [f"- {row.row}: {_cell(row.gap)}" for row in gaps]
    elif plan.kind == "refactor":
        cap = f" The change may be at most {plan.max_changed_lines} lines outside tests." \
            if plan.max_changed_lines else ""
        lines += ["A refactor changes no behaviour, so it has no new check to pass. Its rule is "
                  "that every existing check stays green and no existing test changes, apart "
                  f"from those listed under the blast radius.{cap}"]
    elif plan.kind == "analysis":
        lines += ["No row is checked by a test. The report itself is checked: see below."]
    else:
        lines += ["No acceptance rows."]
    lines.append("")

    if plan.kind == "analysis":
        lines += ["## The report, and what only you can judge", "",
                  "This is an analysis, so it delivers a report as well as code. Each time a "
                  "change touches the report, and again before the work is offered to you, the "
                  "gate builds the report from nothing in the clean container with a seed it "
                  "picks, and compares the result with the copy in the pull request. A number "
                  "that was typed and not computed, or that does not come out the same within "
                  "the repository's tolerance, stops the change.", "",
                  "What the gate cannot check is whether the conclusions follow. Approving this "
                  "brief approves the questions below, not their answers. The report is shown to "
                  "you with the evidence at the end, and an analysis never lands without you.",
                  "", "| ID | What the report will conclude on |", "| --- | --- |"]
        lines += [f"| {j.row} | {_cell(j.statement)} |" for j in plan.judgements]
        lines.append("")

    for title, settled in (("Your answers", plan.answers),
                           ("Raised by a planner and set aside", plan.set_aside)):
        if settled:
            lines += [f"## {title}", ""]
            lines += [f"- {_cell(a.question)} **{_cell(a.answer).rstrip('.')}.**"
                      for a in settled] + [""]
    if plan.questions:
        lines += ["## Questions, and the defaults taken", "",
                  "The plan below assumes each default. Reply on this pull request to change one.",
                  ""]
        for number, question in enumerate(plan.questions, 1):
            options = "; ".join(_cell(option) for option in question.options)
            lines.append(f"{number}. {_cell(question.question)}"
                         + (f" Options: {options}." if options else "")
                         + f" **Default taken: {_cell(question.default).rstrip('.')}.**")
        lines.append("")
    if plan.assumptions:
        lines += ["## Assumptions", ""] + [f"- {_cell(a)}" for a in plan.assumptions] + [""]
    if plan.interfaces.strip():
        lines += ["## Interfaces", "", plan.interfaces.strip(), ""]

    lines += ["## Blast radius", "",
              f"- Deleted or rewritten: {_code_list(plan.blast.deleted)}",
              f"- New dependencies: {_code_list(plan.blast.dependencies)}",
              f"- Existing tests that will change: {_code_list(plan.changed_tests)}"]
    if plan.blast.notes.strip():
        lines += ["", plan.blast.notes.strip()]
    lines.append("")

    lines += ["## Components", "", "| Name | What it is | Paths | Rows | Depends on |",
              "| --- | --- | --- | --- | --- |"]
    for component in plan.components:
        lines.append(f"| {component.name} | {_cell(component.purpose)} | "
                     f"{_code_list(component.paths)} | {', '.join(component.rows) or '-'} | "
                     f"{', '.join(component.depends_on) or 'nothing'} |")
    return "\n".join(lines) + "\n"


def staged_path(slug: str, final: str) -> str:
    """Where a check waits until its component promotes it. The file name is kept, with a
    suffix so that no test runner collects it."""
    return f"{acceptance_dir(slug)}{final.rsplit('/', 1)[-1]}{STAGED_SUFFIX}"


def plan_document(draft: dict, slug: str, request: int | None, kind: str,
                  checks: dict[str, str]) -> str:
    """`plan.yaml` from the planner's draft and the acceptance checks written for it.

    `draft` is the planner's structured result. `checks` maps a row to the text of its
    check. Row fields the back-translation fills in (`asserts`, `gap`) are read from
    the draft's rows when present."""
    document: dict = {"version": 1, "slug": slug, "kind": kind}
    if request:
        document["request"] = request
    document["title"] = str(draft.get("title", "")).strip()
    if draft.get("headline"):
        document["headline"] = str(draft["headline"])
    for key in ("summary", "interfaces"):
        if str(draft.get(key, "")).strip():
            document[key] = str(draft[key]).strip() + "\n"
    if draft.get("questions"):
        document["questions"] = [
            {"question": str(q["question"]), "options": [str(o) for o in q.get("options", [])],
             "default": str(q["default"])} for q in draft["questions"]]
    for key in ("answers", "set_aside"):
        if draft.get(key):
            document[key] = [{"question": str(a["question"]), "answer": str(a["answer"])}
                             for a in draft[key]]
    if draft.get("assumptions"):
        document["assumptions"] = [str(a) for a in draft["assumptions"]]
    rows = draft.get("rows") or []
    components = []
    for component in draft.get("components") or []:
        entry: dict = {"name": component["name"],
                       "paths": [str(p) for p in component.get("paths", [])],
                       "rows": [r["id"] for r in rows if r.get("component") == component["name"]]}
        if component.get("purpose"):
            entry["purpose"] = str(component["purpose"])
        if component.get("depends_on"):
            entry["depends_on"] = [str(d) for d in component["depends_on"]]
        if component.get("class"):
            entry["class"] = component["class"]
        components.append(entry)
    document["components"] = components
    acceptance = []
    for row in rows:
        text = checks[row["id"]]
        entry = {"row": row["id"], "kind": row["kind"],
                 "statement": str(row.get("statement", "")),
                 "threshold": str(row.get("threshold", "")),
                 "source": str(row.get("source", "")),
                 "asserts": str(row.get("asserts", "")),
                 "staged": staged_path(slug, row["final"]),
                 "sha256": hashlib.sha256(text.encode()).hexdigest(),
                 "final": row["final"], "component": row["component"], "check": row["check"]}
        if row.get("short"):
            entry["short"] = str(row["short"])
        if str(row.get("gap", "")).strip():
            entry["gap"] = str(row["gap"])
        acceptance.append(entry)
    if acceptance:
        document["acceptance"] = acceptance
    if draft.get("judgements"):
        document["judgements"] = [{"row": str(j["id"]), "statement": str(j["statement"])}
                                  for j in draft["judgements"]]
    blast = draft.get("blast_radius") or {}
    shown = {key: [str(v) for v in blast.get(key) or []]
             for key in ("changed_tests", "deleted", "dependencies") if blast.get(key)}
    if str(blast.get("notes", "")).strip():
        shown["notes"] = str(blast["notes"]).strip()
    if shown:
        document["blast_radius"] = shown
    if draft.get("max_changed_lines"):
        document["max_changed_lines"] = int(draft["max_changed_lines"])
    return yaml.safe_dump(document, sort_keys=False, allow_unicode=True, width=96,
                          default_flow_style=False)
