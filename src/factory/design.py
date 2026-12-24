"""The design of a staged request: work too large for one brief (design section 2.1.1).

A planner writes the design and the stages it is built in, and the owner approves it as a
pull request that adds `specs/<slug>/design.md` to the trunk. This module holds the design in
the shape of a planner's draft, says what is wrong with one, and renders it. What happens to
it is in `staging.py`.
"""

from __future__ import annotations

import re

from factory.asking import MAX_OPTIONS
from factory.brief import CARD_CHOICES, clip
from factory.contract import Contract
from factory.plan import MAX_QUESTIONS, SPECS_DIR
from factory.planning import normalise
from factory.prompts import STAGE_FIELDS, STAGE_KINDS

MIN_STAGES, MAX_STAGES = 2, 12
_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


def design_path(slug: str) -> str:
    return f"{SPECS_DIR}/{slug}/design.md"


def normalise_design(raw: dict) -> dict:
    """The planner's answer with every field present. It has the empty `rows` and
    `components` of a plan, so that a draft and a council can hold either."""
    plan = normalise(raw)
    return {
        **{key: plan[key] for key in ("title", "headline", "summary", "questions", "assumptions")
           if key in plan},
        "design": str(raw.get("design") or "").strip(),
        "changed": clip(raw.get("changed"), 400),
        "stages": [{**{key: str(stage.get(key) or "").strip() for key in STAGE_FIELDS},
                    "kind": str(stage.get("kind") or "feature").strip()}
                   for stage in raw.get("stages") or [] if isinstance(stage, dict)],
        "rows": [], "components": []}


def keep_begun(design: dict, begun: list[dict]) -> dict:
    """The design with the stages that have landed or are being built as they were."""
    before = {stage["name"]: stage for stage in begun}
    return {**design, "stages": [before.get(s["name"], s) for s in design["stages"]]}


def check_design(design: dict, contract: Contract, begun: list[dict]) -> list[str]:
    """What is wrong with a design, as sentences its author can act on. `begun` holds the
    stages that have landed or are being built, which come first and stay."""
    problems = [f"`{key}` is empty." for key in ("title", "summary", "design") if not design[key]]
    if len(design["questions"]) > MAX_QUESTIONS:
        problems.append(f"There are {len(design['questions'])} questions; at most "
                        f"{MAX_QUESTIONS} are allowed.")
    for question in design["questions"]:
        if not question["question"] or not question["default"]:
            problems.append("Every question needs its text and the default you took.")
        if len(question["options"]) > MAX_OPTIONS:
            problems.append(f"A question can have at most {MAX_OPTIONS} options.")
    stages = design["stages"]
    names = [stage["name"] for stage in stages]
    if not MIN_STAGES <= len(stages) <= MAX_STAGES:
        problems.append(f"There are {len(stages)} stages; there must be {MIN_STAGES} to "
                        f"{MAX_STAGES}.")
    if names[:len(begun)] != [stage["name"] for stage in begun]:
        problems.append("The stages that have landed or are being built come first and keep their "
                        "names: " + ", ".join(f"`{stage['name']}`" for stage in begun) + ".")
    for stage in stages:
        where = f"Stage `{stage['name'] or '(no name)'}`"
        if not _NAME.match(stage["name"]):
            problems.append(f"{where}: use lower-case letters, digits and `-` for its `name`.")
        if names.count(stage["name"]) > 1:
            problems.append(f"{where}: two stages have this name.")
        problems += [f"{where}: `{key}` is empty." for key in ("title", "delivers", "exit")
                     if not stage[key]]
        if stage["kind"] not in STAGE_KINDS:
            problems.append(f"{where}: `kind` must be one of {', '.join(STAGE_KINDS)}.")
        if stage["kind"] == "analysis" and contract.report is None:
            problems.append(f"{where}: the repository's contract does not say how a report is "
                            "built, so it cannot be an analysis.")
    return problems


def _line(text: str) -> str:
    return " ".join(text.split())


def render_design(draft: dict, issue: int) -> str:
    """`design.md`. `draft` is the design with the owner's answers told apart from the
    questions still on their defaults."""
    lines = [f"# Design: {draft['title']}", "",
             f"Request #{issue}. Built in {len(draft['stages'])} stages. Each lands on its own, "
             "after a brief of its own.", "", draft["summary"], "", "## Stages", ""]
    for number, stage in enumerate(draft["stages"], 1):
        lines += [f"### {number}. {_line(stage['title'])}", "", stage["delivers"], "",
                  f"- Done when: {_line(stage['exit'])}"]
        lines += [f"- Try it: {_line(stage['try'])}"] if stage["try"] else []
        lines += [f"- Kind: {stage['kind']}"] if stage["kind"] != "feature" else []
        lines.append("")
    lines += ["## The design", "", draft["design"], ""]
    for title, key in (("Your answers", "answers"),
                       ("Raised by a planner and set aside", "set_aside")):
        if draft.get(key):
            lines += [f"## {title}", ""] + [
                f"- {_line(a['question'])} **{_line(a['answer']).rstrip('.')}.**"
                for a in draft[key]] + [""]
    if draft["questions"]:
        lines += ["## Questions, and the defaults taken", ""]
        for question in draft["questions"]:
            options = "; ".join(_line(option) for option in question["options"])
            lines.append(f"- {_line(question['question'])}"
                         + (f" Options: {options}." if options else "")
                         + f" **Default taken: {_line(question['default']).rstrip('.')}.**")
        lines.append("")
    if draft["assumptions"]:
        lines += ["## Assumptions", ""] + [f"- {_line(a)}" for a in draft["assumptions"]] + [""]
    return "\n".join(lines).rstrip() + "\n"


def design_card(draft: dict, landed: int) -> str:
    """The design as the owner decides on it."""
    lines = [f"**{clip(draft.get('headline') or draft['summary'], 240)}**", ""]
    if draft["changed"]:
        lines += [f"**Changed.** {draft['changed']}", ""]
    lines += ["**Stages**", ""]
    lines += [f"{number}. {'\u2705 ' if number <= landed else ''}**{clip(stage['title'], 80)}** "
              f"Done when: {clip(stage['exit'], 140)}"
              for number, stage in enumerate(draft["stages"], 1)] + [""]
    chosen = [f"{clip(q['question'], 140)} **{clip(q['default'], 100).rstrip('.')}**"
              for q in draft["questions"]]
    shown = max(0, CARD_CHOICES - len(chosen))
    chosen += [clip(a, 160) for a in draft["assumptions"][:shown]]
    if chosen:
        lines += ["**Chosen for you.** Comment to change one.", ""]
        lines += [f"- {line}" for line in chosen]
        if left := len(draft["assumptions"][shown:]):
            lines.append(f"- {left} smaller one(s) under Assumptions below")
        lines.append("")
    return "\n".join(lines)


def stage_request(design: dict, number: int, slug: str, parent: int, target: str) -> str:
    """The body of the request for one stage, in the shape of the issue form."""
    stage = design["stages"][number - 1]

    def section(text: str) -> str:
        return re.sub(r"^###(?=\s)", "####", text, flags=re.MULTILINE)  # not the form's own

    return "\n\n".join([
        "### What", section(stage["delivers"]), f"Done when: {_line(stage['exit'])}",
        f"This is stage {number} of {len(design['stages'])} of #{parent}. The design is in "
        f"`{design_path(slug)}`.",
        "### Why", section(design.get("headline") or design["summary"]),
        "### Kind", stage["kind"],
        "### Council", "- [ ] Plan this with a council",
        "### Target", target]) + "\n"
