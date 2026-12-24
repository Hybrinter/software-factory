"""Checking a planner's draft before anyone else works from it (design section 2.2).

The planner is a model and answers in a fixed JSON shape. Nothing downstream trusts
that answer as it stands: this module says what is wrong with it in terms the planner
can fix, and the daemon sends those problems back. Only a draft with no problems goes
to the acceptance author.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from factory.asking import MAX_OPTIONS
from factory.brief import clip
from factory.contract import Contract
from factory.globs import GlobError, compile_glob, matches_any
from factory.plan import (
    COMPONENT_CLASSES,
    MAX_QUESTIONS,
    SPECS_DIR,
    Plan,
    classes_of,
    holds_output,
)
from factory.prompts import PLANNABLE_ROW_KINDS

MAX_ROWS = 12
MAX_COMPONENTS = 12
MAX_JUDGEMENTS = 6
_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
_ROW = re.compile(r"^[A-Z][A-Z0-9]{0,5}$")
# What makes a row the same row across a revision: if none of these change, the check
# already written for it still stands.
ROW_IDENTITY = ("statement", "kind", "threshold", "check", "final")


def _strings(value) -> list[str]:
    return [str(item).strip() for item in value or [] if str(item).strip()]


def normalise(raw: dict) -> dict:
    """The planner's answer with every field present and of the expected shape."""
    blast = raw.get("blast_radius") or {}
    return {
        "title": " ".join(str(raw.get("title", "")).split())[:80],
        **({"headline": headline} if (headline := clip(raw.get("headline"), 240)) else {}),
        "summary": str(raw.get("summary", "")).strip(),
        "interfaces": str(raw.get("interfaces", "")).strip(),
        "questions": [
            {"question": str(q.get("question", "")).strip(),
             "options": _strings(q.get("options")), "default": str(q.get("default", "")).strip(),
             "blocking": q.get("blocking") is True}
            for q in raw.get("questions") or [] if isinstance(q, dict)],
        "assumptions": _strings(raw.get("assumptions")),
        "rows": [
            {**{key: str(row.get(key, "")).strip()
                for key in ("id", "statement", "kind", "threshold", "source", "component",
                            "check", "final")},
             **({"short": short} if (short := clip(row.get("short"), 100)) else {})}
            for row in raw.get("rows") or [] if isinstance(row, dict)],
        "judgements": [
            {"id": str(j.get("id", "")).strip(),
             "statement": " ".join(str(j.get("statement", "")).split())}
            for j in raw.get("judgements") or [] if isinstance(j, dict)],
        "components": [
            {"name": str(c.get("name", "")).strip(), "purpose": str(c.get("purpose", "")).strip(),
             "paths": _strings(c.get("paths")), "depends_on": _strings(c.get("depends_on")),
             **({"class": c["class"]} if c.get("class") else {})}
            for c in raw.get("components") or [] if isinstance(c, dict)],
        "blast_radius": {"deleted": _strings(blast.get("deleted")),
                         "dependencies": _strings(blast.get("dependencies")),
                         "changed_tests": _strings(blast.get("changed_tests")),
                         "notes": str(blast.get("notes", "")).strip()},
        "max_changed_lines": raw.get("max_changed_lines")
        if isinstance(raw.get("max_changed_lines"), int) else None,
    }


def without_card(plan: dict) -> dict:
    """A plan without the words that only the owner's card shows: they change nothing that
    is built."""
    return {**{key: value for key, value in plan.items() if key != "headline"},
            "rows": [{key: value for key, value in row.items() if key != "short"}
                     for row in plan["rows"]]}


def _cycle(components: list[dict]) -> str | None:
    graph = {c["name"]: c["depends_on"] for c in components}
    done: set[str] = set()

    def visit(name: str, trail: tuple[str, ...]) -> str | None:
        if name in trail:
            return " -> ".join((*trail[trail.index(name):], name))
        if name in done:
            return None
        for dep in graph.get(name, []):
            found = visit(dep, (*trail, name))
            if found:
                return found
        done.add(name)
        return None

    for name in graph:
        found = visit(name, ())
        if found:
            return found
    return None


def check_draft(draft: dict, kind: str, contract: Contract, existing: set[str]) -> list[str]:
    """What is wrong with a normalised draft, as sentences the planner can act on.
    `existing` is every file on the trunk."""
    problems: list[str] = []
    if not draft["title"]:
        problems.append("`title` is empty.")
    if not draft["summary"]:
        problems.append("`summary` is empty.")
    if len(draft["questions"]) > MAX_QUESTIONS:
        problems.append(f"There are {len(draft['questions'])} questions; at most "
                        f"{MAX_QUESTIONS} are allowed.")
    for question in draft["questions"]:
        if not question["question"] or not question["default"]:
            problems.append("Every question needs its text and the default you took.")
        if len(question["options"]) > MAX_OPTIONS:
            problems.append(f"A question has {len(question['options'])} options; at most "
                            f"{MAX_OPTIONS}.")

    components = draft["components"]
    names = [c["name"] for c in components]
    if not components:
        problems.append("`components` is empty.")
    if len(components) > MAX_COMPONENTS:
        problems.append(f"There are {len(components)} components; at most {MAX_COMPONENTS}.")
    for component in components:
        name = component["name"]
        if not _NAME.match(name):
            problems.append(f"Component name `{name}`: use lower-case letters, digits and `-`.")
        if name in ("brief", "sync") or name.startswith("decision"):
            problems.append(f"Component name `{name}` is reserved.")
        if names.count(name) > 1:
            problems.append(f"Two components are named `{name}`.")
        if not component["paths"]:
            problems.append(f"Component `{name}` has no paths.")
        for path in component["paths"]:
            try:
                compile_glob(path)
            except GlobError as err:
                problems.append(f"Component `{name}`, path `{path}`: {err}")
                continue
            if contract.is_protected(path) or path.startswith(f"{SPECS_DIR}/"):
                problems.append(f"Component `{name}` lists `{path}`, which is protected. A "
                                "builder cannot change it; plan around it.")
            elif contract.is_test(path) and path in existing \
                    and not matches_any(path, draft["blast_radius"]["changed_tests"]):
                problems.append(f"Component `{name}` lists the existing test `{path}`. List it "
                                "in `blast_radius.changed_tests` with the reason, or leave it "
                                "alone.")
        for dep in component["depends_on"]:
            if dep not in names:
                problems.append(f"Component `{name}` depends on `{dep}`, which is not a "
                                "component.")
        if component.get("class") not in (None, *COMPONENT_CLASSES):
            problems.append(f"Component `{name}`: `class` must be routine or core.")
    loop = _cycle(components)
    if loop:
        problems.append(f"The components depend on each other in a circle: {loop}.")
    for path in draft["blast_radius"]["changed_tests"]:
        try:
            compile_glob(path)
        except GlobError as err:
            problems.append(f"`blast_radius.changed_tests`, `{path}`: {err}")
            continue
        if contract.is_protected(path):
            problems.append(f"`blast_radius.changed_tests` lists `{path}`, which is protected.")

    rows = draft["rows"]
    if kind == "refactor":
        if rows:
            problems.append("A refactor has no acceptance rows. Leave `rows` empty.")
        if draft.get("judgements"):
            problems.append("Only an analysis has `judgements`. Leave it empty.")
        cap = draft["max_changed_lines"]
        if not cap or cap < 1 or cap > 5000:
            problems.append("A refactor needs `max_changed_lines`: the largest change one "
                            "component makes, between 1 and 5000.")
        return problems

    judgements = draft.get("judgements") or []
    report = contract.report
    if kind == "analysis":
        if report is None:
            problems.append("This repository's contract has no `report` section, so it cannot "
                            "take an analysis. Say so in `summary` and plan nothing else.")
        elif not any(holds_output(c["paths"], report.output) for c in components):
            problems.append(f"No component may write under `{report.output}`, where the report "
                            "is built. Give that directory to the component that writes the "
                            "report.")
        if not judgements:
            problems.append("An analysis needs at least one entry in `judgements`: a conclusion "
                            "the report will state, for the owner to judge.")
        if len(judgements) > MAX_JUDGEMENTS:
            problems.append(f"There are {len(judgements)} judgements; at most {MAX_JUDGEMENTS}.")
        for judgement in judgements:
            where = f"Judgement `{judgement['id']}`"
            if not _ROW.match(judgement["id"]):
                problems.append(f"{where}: an id is a capital letter and digits, such as `J1`.")
            if not judgement["statement"]:
                problems.append(f"{where}: `statement` is empty.")
            if [j["id"] for j in judgements].count(judgement["id"]) > 1 \
                    or any(row["id"] == judgement["id"] for row in rows):
                problems.append(f"{where}: the id is used twice.")
    elif judgements:
        problems.append("Only an analysis has `judgements`. Leave it empty.")
    elif not rows:
        problems.append("A feature needs at least one acceptance row.")
    if len(rows) > MAX_ROWS:
        problems.append(f"There are {len(rows)} rows; at most {MAX_ROWS}.")
    ids = [row["id"] for row in rows]
    finals = [row["final"] for row in rows]
    basenames = [final.rsplit("/", 1)[-1] for final in finals]
    for row in rows:
        where = f"Row `{row['id']}`"
        if not _ROW.match(row["id"]):
            problems.append(f"{where}: an id is a capital letter and digits, such as `A1`.")
        if ids.count(row["id"]) > 1:
            problems.append(f"{where}: the id is used twice.")
        for key in ("statement", "threshold", "source"):
            if not row[key]:
                problems.append(f"{where}: `{key}` is empty.")
        if row["kind"] not in PLANNABLE_ROW_KINDS:
            problems.append(f"{where}: kind `{row['kind']}` is not one of "
                            f"{', '.join(PLANNABLE_ROW_KINDS)}.")
        if row["component"] not in names:
            problems.append(f"{where}: its component `{row['component']}` does not exist.")
        judge = contract.check(row["check"])
        if judge is None or not judge.required:
            problems.append(f"{where}: `{row['check']}` is not a required check of this "
                            "repository.")
        elif not judge.behavioural:
            problems.append(f"{where}: `{row['check']}` is a static check, which cannot judge a "
                            "row. Name a check that runs the code.")
        elif judge.stage == "nightly":
            problems.append(f"{where}: `{row['check']}` runs nightly and cannot judge a row.")
        final = row["final"]
        if not final or final.startswith("/") or ".." in final.split("/") \
                or final.startswith(f"{SPECS_DIR}/") or final.endswith("/"):
            problems.append(f"{where}: `final` must be a file path inside the repository.")
        elif not contract.is_test(final):
            problems.append(f"{where}: `final` is `{final}`, which is not under the "
                            f"repository's test paths ({', '.join(contract.tests)}).")
        elif final in existing:
            problems.append(f"{where}: `{final}` already exists. Each row needs a new file.")
        if finals.count(final) > 1:
            problems.append(f"{where}: another row uses the same `final`.")
        elif basenames.count(final.rsplit("/", 1)[-1]) > 1:
            problems.append(f"{where}: another row's file has the same name. Give each check "
                            "file its own name.")
    owned = {row["component"] for row in rows}
    for component in components:
        name = component["name"]
        if name in owned:
            continue
        if kind == "analysis":
            if report is not None and not holds_output(component["paths"], report.output):
                problems.append(f"Component `{name}` owns no acceptance row and does not write "
                                "the report. Fold it into a neighbour, or give it a row.")
        else:
            problems.append(f"Component `{name}` owns no acceptance row. Fold it into a "
                            "neighbour, or give it a row of its own.")
    return problems


def draft_from_plan(plan: Plan) -> dict:
    """An approved plan in the shape of a planner's draft, so that a decision can amend
    it with the same steps that wrote it."""
    return {
        "title": plan.title, "summary": plan.summary.strip(),
        **({"headline": plan.headline} if plan.headline else {}),
        "interfaces": plan.interfaces.strip(),
        "questions": [{"question": q.question, "options": list(q.options),
                       "default": q.default} for q in plan.questions],
        "answers": [{"question": a.question, "answer": a.answer} for a in plan.answers],
        "set_aside": [{"question": a.question, "answer": a.answer} for a in plan.set_aside],
        "assumptions": list(plan.assumptions),
        "rows": [{"id": a.row, "statement": a.statement, "kind": a.kind,
                  "threshold": a.threshold, "source": a.source, "component": a.component,
                  "check": a.check, "final": a.final,
                  **({"short": a.short} if a.short else {})} for a in plan.acceptance],
        "judgements": [{"id": j.row, "statement": j.statement} for j in plan.judgements],
        "components": [
            {"name": c.name, "purpose": c.purpose, "paths": list(c.paths),
             "depends_on": list(c.depends_on),
             **({"class": c.declared_class} if c.declared_class else {})}
            for c in plan.components],
        "blast_radius": {"deleted": list(plan.blast.deleted),
                         "dependencies": list(plan.blast.dependencies),
                         "changed_tests": list(plan.changed_tests), "notes": plan.blast.notes},
        "max_changed_lines": plan.max_changed_lines,
    }


def draft_class(plan: dict, name: str, contract: Contract) -> str:
    """The class a draft's component will have once its plan is approved."""
    return classes_of({c["name"]: c.get("class") for c in plan["components"]},
                      [(r["component"], r["kind"], r["check"]) for r in plan["rows"]],
                      contract).get(name, "routine")


def unchanged_rows(old: dict | None, new: dict) -> set[str]:
    """Rows of a revised draft that are the same rows as before."""
    before = {row["id"]: row for row in (old or {}).get("rows", [])}
    return {row["id"] for row in new["rows"] if row["id"] in before
            and all(before[row["id"]].get(key) == row.get(key) for key in ROW_IDENTITY)}


class Draft:
    """A request's work in progress before Gate 1, kept on disk between steps.

    `plan` is the planner's checked draft and `request` the text it was planned from. While
    it is being revised, `previous` is the draft the owner commented on; `attempted` is an
    answer the factory could not use, with the reasons in `problems`. `comments` is what the
    owner has written that no plan takes into account yet, and `said` what earlier plans
    did, each as [time, text]. `council` is how far two planners have got with a shared
    plan; see `council.py`. `asking` is the questions as they were last put to
    the owner, `asked` the text of every one they have replied to and `answers` the replies,
    for the brief. For each row, `checks` holds the text of its acceptance check, `authors` the
    vendor's harness that wrote it, `preflight` whether that check fails on the trunk as it
    must, `asserts` the back-translation and `verdicts` the comparison. A row with a check
    that was rejected has the old text in `rejected` and the reason in `feedback`. `reply` is
    what the planner of a design answered the owner, until that is posted."""

    FIELDS = {"plan": None, "request": None, "previous": None, "comments": [], "said": [],
              "council": None, "asking": [], "asked": [], "answers": [], "problems": [],
              "attempted": None, "checks": {}, "authors": {}, "rejected": {}, "feedback": {},
              "rounds": {}, "preflight": {}, "asserts": {}, "verdicts": {}, "gaps": {},
              "reply": ""}

    def __init__(self, path: Path) -> None:
        self.path = path
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        for key, default in self.FIELDS.items():
            setattr(self, key, data.get(key, json.loads(json.dumps(default))))
        if not isinstance(self.comments, list):  # as drafts were kept before `said`
            self.comments = [["", self.comments]] if self.comments else []

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {key: getattr(self, key) for key in self.FIELDS}
        # Written beside and moved into place, so a daemon stopped mid-write leaves
        # the earlier draft and never half of one.
        beside = self.path.with_name(self.path.name + ".new")
        beside.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        os.replace(beside, self.path)

    def rows(self) -> list[dict]:
        return (self.plan or {}).get("rows", [])

    def forget(self, row: str, keep_text: bool = False) -> None:
        """Drop everything derived from a row's check, so that it is written again."""
        text = self.checks.pop(row, None)
        if keep_text and text is not None:
            self.rejected[row] = text
        for store in (self.authors, self.preflight, self.asserts, self.verdicts, self.gaps):
            store.pop(row, None)

    @property
    def council_sits(self) -> bool:
        return self.council is not None and self.council["stage"] != "done"

    def revise(self, words: list[tuple[str, str]], answering: bool = False,
               request: str | None = None) -> None:
        """Have the planner plan again with what the owner wrote. Safe to repeat. A council
        at work keeps its plan: the planner whose turn it is reads the words, and the turns
        are counted again from the first reading. After a council, unless the words answer a
        question, what it had set aside may no longer hold."""
        if self.council_sits:
            for word in words:
                self.settle(word)
            self.council["turn"] = min(self.council["turn"], 1)
            self.request = request or self.request
            return
        if self.council is not None and not answering:
            self.council = {"stage": "done"}
        self.reply = ""
        if self.plan is not None:
            self.previous, self.plan = self.plan, None
        self.comments += [[at, body] for at, body in words if [at, body] not in self.comments]

    def settle(self, word: tuple[str, str]) -> None:
        """Keep something the owner wrote that does not need a new plan."""
        if list(word) not in self.said:
            self.said.append(list(word))

    def answer(self, question: str, answer: str) -> None:
        self.answers = [a for a in self.answers if a["question"] != question]
        self.answers.append({"question": question, "answer": answer})

    def unanswered(self) -> list[dict]:
        """The questions the owner has to settle before checks are written. Each is put to
        them once, whatever the planner marks later."""
        return [q for q in (self.plan or {}).get("questions", [])
                if q.get("blocking") and q["question"] not in self.asked]

    def adopt(self, plan: dict, request: str | None = None) -> None:
        """Take a new plan. Rows that did not change keep their checks."""
        same = unchanged_rows(self.plan or self.previous or self.attempted, plan)
        for row in list(self.checks):
            if row not in same:
                self.forget(row)
        for store in (self.rejected, self.feedback, self.rounds):
            for row in list(store):
                if row not in same:
                    store.pop(row)
        self.plan, self.previous, self.request = plan, None, request
        self.said, self.comments = self.said + self.comments, []
        self.problems, self.attempted = [], None

    def with_translations(self) -> dict:
        """The plan with each row's back-translation and known gap filled in, and the
        questions the owner answered told apart from the defaults."""
        plan = json.loads(json.dumps(self.plan))
        if self.answers:
            settled = {a["question"] for a in self.answers}
            plan["answers"] = self.answers
            plan["questions"] = [q for q in plan["questions"] if q["question"] not in settled]
        if self.council and self.council.get("set_aside"):
            plan["set_aside"] = self.council["set_aside"]
        for row in plan["rows"]:
            row["asserts"] = self.asserts.get(row["id"], "")
            if self.gaps.get(row["id"]):
                row["gap"] = self.gaps[row["id"]]
        return plan
