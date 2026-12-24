"""The feature plan, `specs/<slug>/plan.yaml` (design sections 2.2 and 2.3).

The machine form of the brief the owner approves at Gate 1. The gate reads it from
the trusted branch to learn each component's paths, the acceptance checks it must
promote, and which existing tests the approved blast radius lets it change.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import yaml

from factory.contract import Contract, _Reader
from factory.globs import matches_any

SPECS_DIR = "specs"
STAGED_SUFFIX = ".staged"
PLAN_KINDS = ("feature", "refactor", "analysis")
ROW_KINDS = ("exact", "tolerance", "convergence", "invariant", "reference", "regression",
             "statistical", "judgement")
# A feature of at most this many components has one builder vendor (design section 2.6.4).
SMALL_FEATURE = 3
CORE_ROW_KINDS = ("tolerance", "convergence", "invariant", "statistical")
COMPONENT_CLASSES = ("routine", "core")
MAX_QUESTIONS = 5
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class PlanError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


def _text(value) -> str:
    return "\n".join(str(v) for v in value) if isinstance(value, list) else str(value)


def holds_output(paths, output: str) -> bool:
    """Whether a component with these paths may write files in the report's output
    directory."""
    return matches_any(f"{output}report.md", paths)


def plan_path(slug: str) -> str:
    return f"{SPECS_DIR}/{slug}/plan.yaml"


def acceptance_dir(slug: str) -> str:
    return f"{SPECS_DIR}/{slug}/acceptance/"


@dataclass(frozen=True)
class Component:
    name: str
    paths: tuple[str, ...]
    rows: tuple[str, ...]
    depends_on: tuple[str, ...]
    declared_class: str | None = None  # "core" when the planner raised it; see `class_of`
    purpose: str = ""  # one line for the brief


@dataclass(frozen=True)
class AcceptanceFile:
    """One acceptance check: staged at Gate 1, promoted by the component that fulfils it."""

    row: str
    kind: str
    staged: str
    sha256: str
    final: str
    component: str
    check: str
    # What the owner approves, shown in the brief and again in the evidence report.
    statement: str = ""
    threshold: str = ""
    source: str = ""  # where the threshold comes from
    asserts: str = ""  # the back-translation: what the check's code asserts
    gap: str = ""  # a known difference between the row and its check, stated to the owner
    short: str = ""  # the row in a few words, for the card


@dataclass(frozen=True)
class Judgement:
    """A row no machine can judge, such as a report's conclusion. Nothing is approved in
    advance: the owner is shown the report at Gate 2 (design section 2.5.2)."""

    row: str
    statement: str


@dataclass(frozen=True)
class Question:
    question: str
    options: tuple[str, ...]
    default: str


@dataclass(frozen=True)
class Answer:
    """A question that was settled before the brief, and how."""

    question: str
    answer: str


@dataclass(frozen=True)
class Blast:
    """The blast radius the owner approves. Only `changed_tests` is enforced."""

    deleted: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    notes: str = ""


@dataclass(frozen=True)
class Plan:
    slug: str
    kind: str
    components: tuple[Component, ...]
    acceptance: tuple[AcceptanceFile, ...]
    changed_tests: tuple[str, ...]
    max_changed_lines: int | None
    request: int | None = None  # the issue this feature came from
    title: str = ""
    summary: str = ""  # what will be built, in prose
    headline: str = ""  # what the owner will have, in one sentence, for the card
    interfaces: str = ""  # names and signatures, so a check can be written without the code
    questions: tuple[Question, ...] = ()
    answers: tuple[Answer, ...] = ()
    set_aside: tuple[Answer, ...] = ()  # what one of two planners raised and gave up, and why
    assumptions: tuple[str, ...] = ()
    blast: Blast = Blast()
    judgements: tuple[Judgement, ...] = ()

    def row(self, row: str) -> AcceptanceFile | None:
        return next((a for a in self.acceptance if a.row == row), None)

    def component(self, name: str) -> Component | None:
        return next((c for c in self.components if c.name == name), None)

    def promoted_by(self, component: str) -> list[AcceptanceFile]:
        return [a for a in self.acceptance if a.component == component]

    def may_change_test(self, path: str) -> bool:
        """Whether the approved blast radius lists this existing test."""
        return matches_any(path, self.changed_tests)

    def component_class(self, name: str, contract: Contract) -> str:
        """`core` or `routine`, which picks the builder (design section 2.6.4)."""
        return classes_of({c.name: c.declared_class for c in self.components},
                          [(a.component, a.kind, a.check) for a in self.acceptance],
                          contract).get(name, "routine")


def class_of(declared: str | None, rows, contract: Contract) -> str:
    """The class of a component whose rows are `rows`, each a kind and the check that
    judges it: `core` when the planner says so, or when a row is a numerical claim or is
    judged by a proof check. The planner can raise a component to `core` and not lower it:
    left to choose, it calls nearly everything `routine`."""
    if declared == "core":
        return "core"
    for kind, check in rows:
        judge = contract.check(check)
        if kind in CORE_ROW_KINDS or (judge is not None and judge.kind == "proof"):
            return "core"
    return "routine"


def classes_of(declared: dict[str, str | None], rows: list[tuple[str, str, str]],
               contract: Contract) -> dict[str, str]:
    """The class of every component of a feature, from what the planner declared for each
    and the rows as (component, kind, check). Each class has its own builder, check author
    and reader, so in a small feature one `core` component makes them all `core`."""
    classes = {name: class_of(mark, [(kind, check) for owner, kind, check in rows
                                     if owner == name], contract)
               for name, mark in declared.items()}
    if len(classes) <= SMALL_FEATURE and "core" in classes.values():
        return dict.fromkeys(classes, "core")
    return classes


def load_plan(text: str | bytes, slug: str, contract: Contract) -> Plan:
    """Parse and validate a plan against the contract it will be judged under."""
    problems: list[str] = []
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as err:
        raise PlanError([f"not valid YAML: {err}"]) from err
    top = _Reader(raw, "plan.yaml", problems)

    if top.take("version", int, required=True) not in (1, None):
        problems.append("plan.yaml.version: only version 1 is supported")
    declared = top.take("slug", str, "", required=True)
    if declared != slug:
        problems.append(f"plan.yaml.slug: is '{declared}' but the plan lives under specs/{slug}/")
    if not _SLUG.match(slug):
        problems.append("plan.yaml.slug: use lower-case letters, digits and '-'")
    kind = top.take("kind", str, "feature")
    if kind not in PLAN_KINDS:
        problems.append(f"plan.yaml.kind: must be one of {', '.join(PLAN_KINDS)}")
    request = top.take("request", int)  # the issue number
    title = str(top.take("title", str, ""))
    summary = str(top.take("summary", str, ""))
    headline = str(top.take("headline", str, ""))
    interfaces = str(top.take("interfaces", str, ""))
    assumptions = tuple(str(a) for a in top.take("assumptions", list, []))
    questions: list[Question] = []
    for index, item in enumerate(top.take("questions", list, [])):
        reader = _Reader(item, f"questions[{index}]", problems)
        questions.append(Question(
            question=str(reader.take("question", str, "", required=True)),
            options=tuple(str(o) for o in reader.take("options", list, [])),
            default=str(reader.take("default", str, "", required=True))))
        reader.done()
    if len(questions) > MAX_QUESTIONS:
        problems.append(f"plan.yaml.questions: at most {MAX_QUESTIONS}")
    replies: dict[str, list[Answer]] = {"answers": [], "set_aside": []}
    for key, found in replies.items():
        for index, item in enumerate(top.take(key, list, [])):
            reader = _Reader(item, f"{key}[{index}]", problems)
            found.append(Answer(question=str(reader.take("question", str, "", required=True)),
                                answer=str(reader.take("answer", str, "", required=True))))
            reader.done()

    components: list[Component] = []
    for index, item in enumerate(top.take("components", list, [], required=True)):
        reader = _Reader(item, f"components[{index}]", problems)
        name = str(reader.take("name", str, "", required=True))
        component = Component(
            name=name,
            paths=reader.globs("paths", required=True),
            rows=tuple(str(r) for r in reader.take("rows", list, [])),
            depends_on=tuple(str(d) for d in reader.take("depends_on", list, [])),
            declared_class=reader.take("class", str),  # for model routing, not the gate
            purpose=str(reader.take("purpose", str, "")),
        )
        reader.done()
        if component.declared_class not in (None, *COMPONENT_CLASSES):
            problems.append(f"components[{index}].class: must be routine or core")
        if not _SLUG.match(name):
            problems.append(f"components[{index}].name: use lower-case letters, digits and '-'")
        if name in ("brief", "sync") or name.startswith("decision"):
            problems.append(f"components[{index}].name: '{name}' is reserved")
        if any(c.name == name for c in components):
            problems.append(f"components[{index}]: duplicate name '{name}'")
        components.append(component)
    names = {c.name for c in components}
    for component in components:
        for dep in component.depends_on:
            if dep not in names:
                problems.append(f"components[{component.name}]: unknown dependency '{dep}'")

    acceptance: list[AcceptanceFile] = []
    for index, item in enumerate(top.take("acceptance", list, [])):
        reader = _Reader(item, f"acceptance[{index}]", problems)
        entry = AcceptanceFile(
            row=str(reader.take("row", str, "", required=True)),
            kind=reader.take("kind", str, "exact"),
            staged=reader.take("staged", str, "", required=True),
            sha256=reader.take("sha256", str, "", required=True),
            final=reader.take("final", str, "", required=True),
            component=reader.take("component", str, "", required=True),
            check=reader.take("check", str, "", required=True),
            statement=str(reader.take("statement", str, "")),
            threshold=str(reader.take("threshold", (str, int, float), "")),
            source=str(reader.take("source", str, "")),
            asserts=str(reader.take("asserts", str, "")),
            gap=str(reader.take("gap", str, "")),
            short=str(reader.take("short", str, "")),
        )
        reader.done()
        where = f"acceptance[{entry.row or index}]"
        if entry.kind not in ROW_KINDS:
            problems.append(f"{where}.kind: must be one of {', '.join(ROW_KINDS)}")
        if not (entry.staged.startswith(acceptance_dir(slug))
                and entry.staged.endswith(STAGED_SUFFIX)):
            problems.append(f"{where}.staged: must be {acceptance_dir(slug)}<name>{STAGED_SUFFIX}")
        if not _SHA256.match(entry.sha256):
            problems.append(f"{where}.sha256: not a SHA-256 hex digest")
        if entry.component not in names:
            problems.append(f"{where}.component: unknown component '{entry.component}'")
        if entry.final.startswith(f"{SPECS_DIR}/") or ".." in entry.final.split("/"):
            problems.append(f"{where}.final: not a valid destination")
        judge = contract.check(entry.check)
        if judge is None:
            problems.append(f"{where}.check: the contract has no check '{entry.check}'")
        elif not judge.behavioural:
            # A type checker failing on a missing name would "prove" red for a test
            # that never runs.
            problems.append(f"{where}.check: a static check may not judge an acceptance row")
        if any(a.row == entry.row for a in acceptance):
            problems.append(f"{where}: duplicate row")
        if any(a.final == entry.final for a in acceptance):
            problems.append(f"{where}.final: two rows share this path")
        acceptance.append(entry)

    judgements: list[Judgement] = []
    for index, item in enumerate(top.take("judgements", list, [])):
        reader = _Reader(item, f"judgements[{index}]", problems)
        entry = Judgement(row=str(reader.take("row", str, "", required=True)),
                          statement=str(reader.take("statement", str, "", required=True)))
        reader.done()
        if any(j.row == entry.row for j in judgements) \
                or any(a.row == entry.row for a in acceptance):
            problems.append(f"judgements[{entry.row or index}]: duplicate row")
        judgements.append(entry)
    if judgements and kind != "analysis":
        problems.append("plan.yaml.judgements: only an analysis has rows for the owner's "
                        "judgement")
    if kind == "analysis":
        if contract.report is None:
            problems.append("plan.yaml.kind: an analysis needs `report` in the repository's "
                            "contract, which says how its report is built")
        elif not any(holds_output(c.paths, contract.report.output) for c in components):
            problems.append("plan.yaml.components: no component may write the report's "
                            f"output under `{contract.report.output}`")

    rows = {a.row for a in acceptance}
    for component in components:
        for row in component.rows:
            if row not in rows:
                problems.append(f"components[{component.name}]: unknown row '{row}'")
        owned = {a.row for a in acceptance if a.component == component.name}
        if set(component.rows) != owned:
            problems.append(f"components[{component.name}]: 'rows' and the acceptance entries "
                            "that name this component disagree")
        if kind == "feature" and not owned:
            problems.append(f"components[{component.name}]: owns no acceptance row; "
                            "merge it into a neighbour")
        if kind == "analysis" and not owned and contract.report is not None \
                and not holds_output(component.paths, contract.report.output):
            problems.append(f"components[{component.name}]: owns no acceptance row and does "
                            "not write the report; merge it into a neighbour")
    if kind == "analysis" and not judgements:
        problems.append("plan.yaml.judgements: an analysis needs at least one conclusion for "
                        "the owner to judge")

    blast = _Reader(top.take("blast_radius", dict, {}), "blast_radius", problems)
    changed_tests = blast.globs("changed_tests")
    # Shown to the owner in the brief; not enforced here.
    deleted = blast.take("deleted", (list, str), [])
    dependencies = blast.take("dependencies", (list, str), [])
    shown = Blast(
        deleted=tuple(str(d) for d in ([deleted] if isinstance(deleted, str) else deleted)),
        dependencies=tuple(str(d) for d in ([dependencies] if isinstance(dependencies, str)
                                            else dependencies)),
        notes=_text(blast.take("notes", (list, str), "")))
    blast.done()

    plan = Plan(
        slug=slug,
        kind=kind,
        components=tuple(components),
        acceptance=tuple(acceptance),
        changed_tests=changed_tests,
        max_changed_lines=top.take("max_changed_lines", int),
        request=request,
        title=title,
        summary=summary,
        headline=headline,
        interfaces=interfaces,
        questions=tuple(questions),
        answers=tuple(replies["answers"]),
        set_aside=tuple(replies["set_aside"]),
        assumptions=assumptions,
        blast=shown,
        judgements=tuple(judgements),
    )
    top.done()
    if problems:
        raise PlanError(problems)
    return plan
