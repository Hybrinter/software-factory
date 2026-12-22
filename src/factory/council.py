"""Planning a larger request with a planner from another vendor (design section 2.2).

The planner plans alone first. If code finds that plan large or uncertain, a second
planner, who has not seen it, plans the same request. The second then says where it would
build something different, the first answers each point and revises its plan, and the
second chooses once more on what is still open. No model says whether they agree: they do
when both chose the same option on every point. What stays open is put to the owner before
any check is written, with both reasons.

    rival -> object -> (no points: done) -> answer -> (all taken: done) -> vote -> done
"""

from __future__ import annotations

import re

from factory import intake
from factory import store as st
from factory.asking import match_option
from factory.planning import Draft, normalise
from factory.prompts import (
    ANSWER_SCHEMA,
    OBJECT_SCHEMA,
    PLAN_OUTCOMES,
    PLAN_SCHEMA,
    VOTE_SCHEMA,
    object_prompt,
    planner_prompt,
    vote_prompt,
)

MAX_POINTS = 6
MANY_QUESTIONS, MANY_ROWS, MANY_COMPONENTS = 3, 7, 4
VENDORS = {"claude": "Claude", "agy": "Gemini"}
_NUMBER = re.compile(r"\d+(?:\.\d+)?(?:e[+-]?\d+)?", re.IGNORECASE)


def wanted(plan: dict, kind: str, asked: str) -> bool:
    """Whether a plan gets a second planner. `asked` is what the request says about it."""
    if asked != "auto":
        return asked == "always"
    blast = plan["blast_radius"]
    return kind == "analysis" or len(plan["questions"]) >= MANY_QUESTIONS \
        or len(plan["rows"]) >= MANY_ROWS or len(plan["components"]) >= MANY_COMPONENTS \
        or bool(blast["dependencies"] or blast["changed_tests"])


def differences(first: dict, second: dict) -> dict[str, str]:
    """Where two plans differ in something code can compare, by ID. The second planner has
    to say of each whether it matters."""
    def numbers(plan: dict) -> set[str]:
        return {n.lower() for row in plan["rows"] for n in _NUMBER.findall(row["threshold"])}

    found = []
    for what, of in (
        ("paths", lambda plan: {p for c in plan["components"] for p in c["paths"]}),
        ("new dependencies", lambda plan: set(plan["blast_radius"]["dependencies"])),
        ("existing tests to change", lambda plan: set(plan["blast_radius"]["changed_tests"])),
        ("files deleted or rewritten", lambda plan: set(plan["blast_radius"]["deleted"])),
        ("numbers in thresholds", numbers),
    ):
        one, two = of(first), of(second)
        only = [f"only the {name} has {_listed(items)}" for name, items in
                (("first plan", one - two), ("second", two - one)) if items]
        if only:
            found.append(f"{what}: {'; '.join(only)}")
    one, two = len(first["components"]), len(second["components"])
    if one != two:
        found.append(f"components: the first plan has {one}, the second {two}")
    return {f"D{n}": text for n, text in enumerate(found, 1)}


def _listed(items: set[str]) -> str:
    return ", ".join(f"`{item}`" for item in sorted(items))


def read_points(answer: dict, known: dict[str, str]) -> tuple[list[dict], list[str]]:
    """The second planner's points, and what is wrong with them. The first option of a
    point is what the first plan does, so choosing it is no disagreement."""
    points, problems = [], []
    settled = {str(d) for d in answer.get("accepted") or []}
    for raw in answer.get("points") or []:
        question = " ".join(str(raw.get("question", "")).split())
        options = [" ".join(str(o).split()) for o in raw.get("options") or []]
        choice = match_option(str(raw.get("choice", "")), options)
        settled |= {str(d) for d in raw.get("about") or []}
        if not question or not 2 <= len(options) <= 4 or choice is None:
            problems.append(f"The point `{question or '(no question)'}` needs a question, two to "
                            "four options and a `choice` that is one of them, word for word.")
        elif choice:
            points.append({"id": f"P{len(points) + 1}", "question": question,
                           "options": options, "second": choice, "first": 0,
                           "second_why": _line(raw.get("reason")), "first_why": ""})
    if len(points) > MAX_POINTS:
        problems.append(f"There are {len(points)} points; at most {MAX_POINTS}. Keep those "
                        "that matter most.")
    missed = [d for d in known if d not in settled]
    if missed:
        problems.append(f"Nothing was said of {', '.join(missed)}. List each in `accepted` or in "
                        "the `about` of a point.")
    return points, problems


def read_choices(answers: list, points: list[dict]) -> tuple[dict[str, tuple[int, str]],
                                                            list[str]]:
    """The option chosen on each point and why, and what is wrong."""
    given = {str(a.get("id")): a for a in answers or [] if isinstance(a, dict)}
    chosen, problems = {}, []
    for point in points:
        answer = given.get(point["id"]) or {}
        choice = match_option(str(answer.get("choice", "")), point["options"])
        if choice is None:
            problems.append(f"Point {point['id']} needs a `choice` that is one of its options, "
                            "word for word.")
        else:
            chosen[point["id"]] = choice, _line(answer.get("reason"))
    return chosen, problems


def _line(text) -> str:
    return " ".join(str(text or "").split())[:400]


class CouncilSteps:
    """Mixed into the daemon. Where the council stands is in the draft, so each step can be
    repeated. It meets once, on the first plan that is made of a request's text."""

    def council_step(self, request: st.RequestState, draft: Draft,
                     asked: intake.Request | None) -> bool | None:
        """Do the council's next run. None when there is nothing left for it to do."""
        council = draft.council
        if council is not None and council["stage"] in ("off", "done"):
            return None
        if asked is None:
            return False  # the issue could not be read just now
        if council is None:
            if not wanted(draft.plan, request.kind, asked.council):
                draft.council = {"stage": "off"}
                draft.save()
                return None
            draft.council = council = {"stage": "rival", "points": [], "problems": []}
            draft.save()
            self.note(request, "a second planner is asked, because the plan is large or uncertain"
                      if asked.council == "auto" else "a second planner is asked, as requested")
        view = self.trunk_view(request)
        if view is None:
            return True
        return {"rival": self.rival_step, "object": self.object_step,
                "answer": self.answer_points_step,
                "vote": self.vote_step}[council["stage"]](request, draft, view)

    def council_moves(self, request: st.RequestState, draft: Draft, stage: str,
                      text: str) -> bool:
        draft.council.update(stage=stage, problems=[])
        draft.save()
        request.failures, request.note = 0, text
        self.store.save_request(request)
        self.note(request, text)
        return True

    def council_fails(self, request: st.RequestState, draft: Draft, problems: list[str]) -> bool:
        draft.council["problems"] = problems
        draft.save()
        return self.fail_request(request, "The second planner's answer could not be used: "
                                 + " ".join(problems))

    def rival_step(self, request: st.RequestState, draft: Draft, view) -> bool:
        prompt = planner_prompt(view[4], request.kind, draft.request or "",
                                said=[body for _at, body in draft.said],
                                others=self.other_plans(request) or None)
        result = self.planning_run(request, view, "council", prompt=prompt, schema=PLAN_SCHEMA,
                                   outcomes=PLAN_OUTCOMES)
        if isinstance(result, bool):
            return result
        council = draft.council
        if result.detail["outcome"] == "decline":
            council["points"] = [{
                "id": "P1", "question": "Can this be done in this repository at all?",
                "options": ["yes, as planned", "no"], "first": 0, "second": 1, "first_why": "",
                "second_why": _line(result.detail.get("reason"))}]
            return self.council_moves(request, draft, "answer",
                                      "the second planner says this cannot be done")
        council["rival"] = normalise(result.detail)
        return self.council_moves(request, draft, "object", "the second planner has planned")

    def object_step(self, request: st.RequestState, draft: Draft, view) -> bool:
        council = draft.council
        known = differences(draft.plan, council["rival"])
        prompt = object_prompt(draft.request or "", [body for _at, body in draft.said],
                               draft.plan, council["rival"], known, MAX_POINTS,
                               council["problems"])
        result = self.planning_run(request, view, "council", prompt=prompt, schema=OBJECT_SCHEMA)
        if isinstance(result, bool):
            return result
        points, problems = read_points(result.detail, known)
        if problems:
            return self.council_fails(request, draft, problems)
        council["points"] = points
        if not points:
            return self.council_ends(request, draft)
        return self.council_moves(request, draft, "answer",
                                  f"the second planner raised {len(points)} point(s)")

    def answer_points_step(self, request: st.RequestState, draft: Draft, view) -> bool:
        """The planner answers each point and revises its plan to what it now chooses."""
        points = draft.council["points"]
        prompt = planner_prompt(view[4], request.kind, draft.request or "", previous=draft.plan,
                                said=[body for _at, body in draft.said], points=points,
                                problems=draft.problems or None, attempted=draft.attempted,
                                others=self.other_plans(request) or None)
        result = self.planning_run(request, view, "plan", prompt=prompt, schema=ANSWER_SCHEMA,
                                   outcomes=PLAN_OUTCOMES)
        if isinstance(result, bool):
            return result
        chosen, problems = read_choices(result.detail.get("points"), points)
        plan = self.usable_plan(request, draft, view, result.detail, problems)
        if plan is None:
            return True
        for point in points:
            point["first"], point["first_why"] = chosen[point["id"]]
        draft.adopt(plan, draft.request)
        open_points = sum(point["first"] != point["second"] for point in points)
        if not open_points:
            return self.council_ends(request, draft)
        return self.council_moves(request, draft, "vote", f"the planner kept {open_points} of "
                                  f"{len(points)} point(s) as it had them")

    def vote_step(self, request: st.RequestState, draft: Draft, view) -> bool:
        council = draft.council
        still = [p for p in council["points"] if p["first"] != p["second"]]
        prompt = vote_prompt(draft.request or "", [body for _at, body in draft.said], still,
                             council["problems"])
        result = self.planning_run(request, view, "council", prompt=prompt, schema=VOTE_SCHEMA,
                                   reads=False)
        if isinstance(result, bool):
            return result
        chosen, problems = read_choices(result.detail.get("votes"), still)
        if problems:
            return self.council_fails(request, draft, problems)
        for point in still:
            point["second"], point["second_why"] = chosen[point["id"]]
        return self.council_ends(request, draft)

    def council_ends(self, request: st.RequestState, draft: Draft) -> bool:
        """Keep what both chose for the brief, and make a question of the rest. The plan
        stands on the planner's own choices, so those are the defaults."""
        first, second = (VENDORS[self.config.routes[job].harness] for job in ("plan", "council"))
        council = draft.council
        split = [p for p in council["points"] if p["first"] != p["second"]]
        draft.plan["questions"] += [
            {"question": p["question"], "options": p["options"],
             "default": p["options"][p["first"]], "blocking": True,
             "views": [[first, p["first"], p["first_why"]], [second, p["second"], p["second_why"]]]}
            for p in split]
        council["settled"] = [{"question": p["question"], "answer": p["options"][p["first"]]}
                              for p in council["points"] if p not in split]
        return self.council_moves(request, draft, "done", "the two planners differ on "
                                  f"{len(split)} point(s)" if split else "the two planners agree")
