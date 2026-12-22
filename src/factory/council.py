"""Planning a request with two planners from different vendors (design section 2.2).

The owner asks for it with the `Council` box on the request. Each planner plans without
seeing the other's work and then criticises both plans. After that they write one shared
plan in turns: whoever's turn it is signs the plan as it stands, or says what is wrong with
it and hands over a plan of its own. Both have signed when one signs what the other wrote,
so no model judges whether they agree. Either may stop at any turn to ask the owner.

    rival -> critique, critique -> turn, turn, ... -> done

Code holds them to two things: every criticism is answered, and there are at most four turns
after the owner last changed something. What they still differ on then is put to the owner.
"""

from __future__ import annotations

from factory import intake
from factory import store as st
from factory.asking import MAX_OPTIONS, match_option
from factory.plan import MAX_QUESTIONS
from factory.planning import Draft, normalise
from factory.prompts import (
    CRITIQUE_SCHEMA,
    PLAN_OUTCOMES,
    PLAN_SCHEMA,
    critique_prompt,
    planner_prompt,
    turn_schema,
)

MAX_TURNS = 4
JOBS = ("plan", "council")  # planner A's route and planner B's
LETTERS = "AB"
VENDORS = {"claude": "Claude", "agy": "Gemini"}


def _line(text) -> str:
    return " ".join(str(text or "").split())[:600]


def read_points(raw, by: int, start: int) -> tuple[list[dict], list[str]]:
    """What a planner says is wrong with a plan, numbered on from `start`, and what is
    wrong with how it said so."""
    points, problems = [], []
    for item in raw or []:
        what, why = _line(item.get("what")), _line(item.get("why"))
        if not what or not why:
            problems.append("Every entry in `points` needs `what` is wrong and `why` it matters.")
            continue
        of = item.get("of")
        points.append({"id": f"P{start + len(points) + 1}", "by": by, "what": what, "why": why,
                       "of": of if of in ("A", "B", "both") else "", "reply": None})
    return points, problems


def read_replies(raw, waiting: list[dict]) -> tuple[dict[str, dict], list[str]]:
    """The reply to each point that waits for one."""
    given = {str(r.get("id")): r for r in raw or [] if isinstance(r, dict)}
    replies, problems = {}, []
    for point in waiting:
        reply = given.get(point["id"])
        why = _line((reply or {}).get("why"))
        if reply is None:
            problems.append(f"Point {point['id']} has no reply. Answer every open point in "
                            "`replies`.")
        elif reply.get("taken") is not True and not why:
            problems.append(f"Point {point['id']} is not taken, so its reply needs a `why`.")
        else:
            replies[point["id"]] = {"taken": reply.get("taken") is True, "why": why}
    return replies, problems


def read_questions(raw, asked: list[str], most: int) -> tuple[list[dict], list[str]]:
    """The questions a planner has for the owner, without those already put to them."""
    questions = [{**q, "blocking": True} for q in normalise({"questions": raw})["questions"]
                 if q["question"] not in asked]
    problems = []
    if any(not q["question"] or not q["default"] for q in questions):
        problems.append("Every question needs its text and the default you would take.")
    if any(len(q["options"]) > MAX_OPTIONS for q in questions):
        problems.append(f"A question can have at most {MAX_OPTIONS} options.")
    if len(questions) > most:
        problems.append(f"There are {len(questions)} questions; at most {most}.")
    return questions, problems


def read_open(raw, points: list[dict], asked: list[str], sides: tuple[str, str],
              ) -> tuple[list[dict], list[str], set[str]]:
    """What the last reader will not sign, as questions for the owner that hold both sides,
    what is wrong with them, and the points they contest. `sides` is the vendor that wrote
    the plan and the one that will not sign it. A question's first option is the plan."""
    by_id = {p["id"]: p for p in points}
    questions, problems, contested = [], [], set()
    for item in raw or []:
        question = _line(item.get("question"))
        options = [_line(o) for o in item.get("options") or []]
        choice, why = match_option(str(item.get("choice", "")), options), _line(item.get("why"))
        if not question or not why or not 2 <= len(options) <= 4 or not choice:
            problems.append(f"`{question or '(no question)'}` needs a question, a `why`, two to "
                            "four options with what the plan does first, and a `choice` that is "
                            "another of them, word for word.")
            continue
        if question in asked:
            problems.append(f"The owner has already answered `{question}`.")
        point = by_id.get(str(item.get("about", "")))
        views = [[sides[1], choice, why]]
        if point is not None:
            contested.add(point["id"])
            if point["reply"] and point["reply"]["why"]:
                views.insert(0, [sides[0], 0, point["reply"]["why"]])
        questions.append({"question": question, "options": options, "default": options[0],
                          "blocking": True, "views": views})
    if not questions and not problems:
        problems.append("`open` is empty. Sign the plan, or say what you will not sign.")
    if len(questions) > MAX_QUESTIONS:
        problems.append(f"There are {len(questions)} entries in `open`; at most {MAX_QUESTIONS}. "
                        "Keep those that matter most.")
    return questions, problems, contested


def first_writer(views: list[dict]) -> int:
    """Who writes the shared plan first: the author of the plan both would build on, or the
    only one who wants neither. Failing that, planner A."""
    bases = [view["base"] for view in views]
    if bases[0] == bases[1] and bases[0] in LETTERS:
        return LETTERS.index(bases[0])
    return 1 if bases[1] == "neither" and bases[0] != "neither" else 0


class CouncilSteps:
    """Mixed into the daemon. Where the council stands is in the draft, so each step can be
    repeated. `draft.plan` is planner A's own plan until there is a shared one. A council
    meets once: what the owner changes after it goes to the planner alone."""

    def council_step(self, request: st.RequestState, draft: Draft,
                     asked: intake.Request | None) -> bool | None:
        """Do the council's next run. None when there is nothing for it to do."""
        council = draft.council
        if council is not None and council["stage"] == "done":
            return None
        if asked is None:
            return False  # the issue could not be read just now
        if not asked.council:
            if council is not None:
                draft.council = None
                draft.save()
                self.note(request, "the owner called the council off; the plan stands as it is")
            return None
        if council is None:
            draft.council = council = {
                "stage": "rival", "by": 1, "turn": 0, "plans": [draft.plan, None],
                "declined": "", "views": [], "points": [], "questions": []}
            draft.save()
            self.note(request, "the council meets, as the request asks")
        waiting = [q for q in council["questions"] if q["question"] not in draft.asked]
        if waiting and council["stage"] == "turn":  # not before both have been heard
            return self.ask(request, draft, waiting)
        view = self.trunk_view(request)
        if view is None:
            return True
        return {"rival": self.rival_step, "critique": self.critique_step,
                "turn": self.turn_step}[council["stage"]](request, draft, view)

    def council_moves(self, request: st.RequestState, draft: Draft, text: str, **to) -> bool:
        draft.council.update(to)
        draft.problems, draft.attempted = [], None
        draft.save()
        request.failures, request.note = 0, text
        self.store.save_request(request)
        self.note(request, text)
        return True

    def council_fails(self, request: st.RequestState, draft: Draft, problems: list[str]) -> bool:
        draft.problems, draft.attempted = problems, None
        draft.save()
        return self.fail_request(request, f"Planner {LETTERS[draft.council['by']]}'s answer could "
                                 "not be used: " + " ".join(problems))

    def rival_step(self, request: st.RequestState, draft: Draft, view) -> bool:
        """Planner B plans without being told that there is another plan."""
        prompt = planner_prompt(view[4], request.kind, draft.request or "",
                                said=[body for _at, body in draft.said],
                                others=self.other_plans(request) or None)
        result = self.planning_run(request, view, JOBS[1], prompt=prompt, schema=PLAN_SCHEMA,
                                   outcomes=PLAN_OUTCOMES)
        if isinstance(result, bool):
            return result
        if result.detail["outcome"] == "decline":
            draft.council["declined"] = _line(result.detail.get("reason")) or "no reason given"
        else:
            draft.council["plans"][1] = normalise(result.detail)
        return self.council_moves(request, draft, "both planners have planned",
                                  stage="critique", by=0)

    def critique_step(self, request: st.RequestState, draft: Draft, view) -> bool:
        """One planner criticises both plans. B is not shown what A said of them, only what
        A would ask the owner, so that nothing is asked twice."""
        council, by = draft.council, draft.council["by"]
        most = MAX_QUESTIONS - len(council["questions"])
        prompt = critique_prompt(draft.request or "", [body for _at, body in draft.said],
                                 council, by, most, draft.problems)
        result = self.planning_run(request, view, JOBS[by], prompt=prompt, schema=CRITIQUE_SCHEMA)
        if isinstance(result, bool):
            return result
        answer = result.detail
        points, problems = read_points(answer.get("points"), by, len(council["points"]))
        questions, wrong = read_questions(
            answer.get("questions"),
            [*draft.asked, *(q["question"] for q in council["questions"])], most)
        problems += wrong
        base = answer.get("base")
        if base not in ("A", "B", "neither") or (base == "B" and council["plans"][1] is None):
            problems.append("`base` must name a plan there is, or be `neither`.")
        if problems:
            return self.council_fails(request, draft, problems)
        council["views"].append({"base": base, "why": _line(answer.get("why"))})
        council["points"] += points
        council["questions"] += questions
        if by == 0:
            return self.council_moves(request, draft, f"planner A raised {len(points)} point(s)",
                                      by=1)
        if not council["points"] and not council["questions"] \
                and all(v["base"] == "A" for v in council["views"]):
            return self.council_ends(request, draft)  # nothing to change in A's plan
        return self.council_moves(request, draft, f"planner B raised {len(points)} point(s)",
                                  stage="turn", by=first_writer(council["views"]))

    def turn_step(self, request: st.RequestState, draft: Draft, view) -> bool:
        """Sign the shared plan, replace it, or ask the owner. On the last turn it is not
        replaced, because nobody would be left to sign the new one."""
        council, by, turn = draft.council, draft.council["by"], draft.council["turn"] + 1
        shared = turn > 1
        outcomes = ("plan", "ask") if not shared else \
            ("sign", "split", "ask") if turn >= MAX_TURNS else ("sign", "plan", "ask")
        prompt = planner_prompt(view[4], request.kind, draft.request or "",
                                said=[body for _at, body in draft.said],
                                council={**council, "shared": draft.plan if shared else None,
                                         "left": MAX_TURNS - turn},
                                problems=draft.problems or None, attempted=draft.attempted,
                                others=self.other_plans(request) or None)
        result = self.planning_run(request, view, JOBS[by], prompt=prompt,
                                   schema=turn_schema(outcomes), outcomes=outcomes)
        if isinstance(result, bool):
            return result
        answer, outcome, name = result.detail, result.detail["outcome"], f"planner {LETTERS[by]}"
        if outcome == "ask":
            questions, problems = read_questions(answer.get("questions"), draft.asked,
                                                 MAX_QUESTIONS)
            if not questions:
                problems.append("There is no new question to ask. What the owner has answered is "
                                "shown above.")
            if problems:
                return self.council_fails(request, draft, problems)
            return self.council_moves(request, draft, f"{name} has {len(questions)} question(s) "
                                      "for the owner", questions=questions)
        if outcome == "sign" or (shared and normalise(answer) == draft.plan):
            return self.council_ends(request, draft)
        if outcome == "split":
            vendors = [VENDORS[self.config.routes[job].harness] for job in JOBS]
            questions, problems, contested = read_open(
                answer.get("open"), council["points"], draft.asked,
                (vendors[1 - by], vendors[by]))
            if problems:
                return self.council_fails(request, draft, problems)
            return self.council_ends(request, draft, questions, contested)
        waiting = [p for p in council["points"] if p["reply"] is None]
        replies, problems = read_replies(answer.get("replies"), waiting)
        points, wrong = read_points(answer.get("points"), by, len(council["points"])) \
            if shared else ([], [])
        problems += wrong
        if shared and not points and not wrong:
            problems.append("You replaced the shared plan without saying what was wrong with it. "
                            "Say so in `points`, or sign it.")
        plan = self.usable_plan(request, draft, view, answer, problems)
        if plan is None:
            return True
        for point in waiting:
            point["reply"] = replies[point["id"]]
        council["points"] += points
        draft.adopt(plan, draft.request)
        return self.council_moves(request, draft, f"turn {turn}: {name} "
                                  + ("revised" if shared else "wrote") + " the shared plan",
                                  turn=turn, by=1 - by)

    def council_ends(self, request: st.RequestState, draft: Draft,
                     split: list[dict] | None = None, contested: set[str] = frozenset()) -> bool:
        """Keep for the brief what one planner raised and gave up, and make questions of
        what it did not. The plan stands meanwhile, so what it does is the default."""
        council, split = draft.council, split or []
        draft.plan["questions"] += split
        set_aside = [{"question": f"{VENDORS[self.config.routes[JOBS[p['by']]].harness]}: "
                                  f"{p['what']}", "answer": p["reply"]["why"]}
                     for p in council["points"]
                     if p["reply"] and not p["reply"]["taken"] and p["id"] not in contested]
        return self.council_moves(
            request, draft, f"the planners still differ on {len(split)} point(s)" if split
            else "both planners signed the plan", stage="done", set_aside=set_aside)
