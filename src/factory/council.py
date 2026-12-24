"""Planning a request with two planners from different vendors (design section 2.2).

The owner asks for it with the `Council` box on the request. Each planner plans without
seeing the other's work and then criticises both plans, both at the same time. After that
they write one shared plan in turns: whoever's turn it is signs the plan as it stands, or
says what is wrong with it and hands over a plan of its own. Both have signed when one signs
what the other wrote, so no model judges whether they agree. Either may stop at any turn to
ask the owner.

    apart (A and B) -> critique (A and B) -> turn, turn, ... -> done

Code holds them to two things: every criticism is answered, and there are at most four turns
after the owner last changed something. What they still differ on then is put to the owner.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed

from factory import intake
from factory import store as st
from factory.asking import MAX_OPTIONS, match_option
from factory.plan import MAX_QUESTIONS
from factory.planning import Draft, normalise
from factory.prompts import (
    CRITIQUE_SCHEMA,
    critique_prompt,
    outcomes_of,
    planner_prompt,
    turn_schema,
)

MAX_TURNS = 4
OWN_QUESTIONS = 3  # that each planner may have before the shared plan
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
        if draft.council is not None and draft.council["stage"] == "done":
            return None
        if asked is None:
            return False  # the issue could not be read just now
        if not self.council_called(request, draft, asked):
            return None
        council = draft.council
        waiting = [q for q in council["questions"] if q["question"] not in draft.asked]
        if waiting and council["stage"] == "turn":  # not before both have been heard
            return self.ask(request, draft, waiting)
        view = self.trunk_view(request)
        if view is None:
            return True
        if council["stage"] == "apart":
            return self.apart_step(request, draft, view, draft.request or asked.text())
        step = self.critique_step if council["stage"] == "critique" else self.turn_step
        return step(request, draft, view)

    def council_called(self, request: st.RequestState, draft: Draft,
                       asked: intake.Request) -> bool:
        """Whether a council is at work on the request, once it has met or been called off
        as the box on the request says."""
        if draft.council is None and asked.council:
            # The state first: stopped between the two, the council is called again.
            request.state, request.note = st.R_DRAFTING, "the council meets, as the request asks"
            self.store.save_request(request)
            draft.council = {
                "stage": "apart", "by": 0, "turn": 0, "plans": [None, None], "declined": "",
                "problems": [[], []], "heard": [None, None],
                "views": [], "points": [], "questions": []}
            draft.save()
            self.note(request, request.note)
        elif draft.council_sits and not asked.council:
            draft.council = None
            draft.save()
            self.note(request, "the owner called the council off; the plan stands as it is")
        return draft.council_sits

    def together(self, request: st.RequestState, draft: Draft, view, jobs: dict[int, dict],
                 keep) -> bool:
        """Have each planner in `jobs` do its run at the same time as the other. An answer is
        saved as soon as it is there, so a stop, a usage limit or a failure of one planner
        never costs the other's run. `keep(by, answer)` takes an answer into the draft and
        gives what is wrong with it, and why the request has to stop, if it has to."""
        _target, workshop, _hub, tip, contract = view
        image = self._images(workshop.repo, contract, tip)  # once, not by both at once
        moved, wrong, stop, error = False, [], "", None
        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            runs = {pool.submit(self.planner_run, request, view, "council", JOBS[by],
                                image=image, **job): by for by, job in jobs.items()}
            for run in as_completed(runs):
                by, name = runs[run], f"Planner {LETTERS[runs[run]]}"
                try:
                    result = run.result()
                except Exception as err:  # raised below, when the other one is done too
                    error = err
                    continue
                if result is None:
                    continue  # its vendor's queue is parked
                moved = True
                if not result.ok:
                    wrong.append(f"{name} gave no answer ({result.failure}): {result.summary}")
                    continue
                if self.scanner.scan(result.text, f"{name}'s answer"):
                    stop = (f"{name}'s output held a credential, so it was discarded and the "
                            "request was stopped.")
                    continue
                problems, why = keep(by, result.detail)
                draft.council["problems"][by] = problems
                draft.save()
                stop = stop or why
                if problems:
                    wrong.append(f"{name}'s answer could not be used: " + " ".join(problems))
        if stop:
            self.stop_request(request, stop)
        elif wrong:
            self.fail_request(request, " ".join(wrong))
        if error is not None:
            raise error
        return moved

    def council_moves(self, request: st.RequestState, draft: Draft, text: str, **to) -> bool:
        draft.council.update(to)
        draft.council["problems"] = [[], []]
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

    def apart_step(self, request: st.RequestState, draft: Draft, view, text: str) -> bool:
        """Each planner plans without seeing the other's plan, and planner B without being told
        that there is one. A plan that was there when the council was called is planner A's."""
        council, said = draft.council, [body for _at, body in draft.said]
        others = self.other_plans(request) or None
        schema, stage = self.plan_schema(request), self.stage_note(request)
        ask = {"schema": schema, "outcomes": outcomes_of(schema)}
        jobs = {}
        if draft.plan is None:
            jobs[0] = {**ask, "prompt": planner_prompt(
                view[4], request.kind, text, previous=draft.previous, said=said,
                comments="\n\n".join(body for _at, body in draft.comments),
                problems=draft.problems or None, attempted=draft.attempted, others=others,
                stage=stage)}
        if council["plans"][1] is None and not council["declined"]:
            jobs[1] = {**ask, "prompt": planner_prompt(
                view[4], request.kind, text, others=others, stage=stage,
                said=[*said, *(body for _at, body in draft.comments)])}

        def keep(by: int, answer: dict) -> tuple[list[str], str]:
            reason = str(answer.get("reason") or "") if answer["outcome"] == "decline" else None
            if by == 1:
                if reason is None:
                    council["plans"][1] = self.shaped(request, answer)
                else:
                    council["declined"] = _line(reason) or "no reason given"
                self.note(request, "planner B has planned")
                return [], ""
            if reason is not None:
                return [], f"The planner says this request cannot be done here: {reason[:2000]}"
            plan = self.shaped(request, answer)
            problems = self.plan_problems(request, view, plan)
            if problems:
                draft.problems, draft.attempted = problems, plan
                return problems, ""
            draft.adopt(plan, text)
            self.note(request, f"planner A has planned: {self.size_of(plan)}")
            return [], ""

        moved = self.together(request, draft, view, jobs, keep) if jobs else True
        if request.state == st.R_STOPPED or draft.plan is None \
                or (council["plans"][1] is None and not council["declined"]):
            return moved
        return self.council_moves(request, draft, "both planners have planned", stage="critique",
                                  plans=[draft.plan, council["plans"][1]])

    def critique_step(self, request: st.RequestState, draft: Draft, view) -> bool:
        """Each planner criticises both plans, without seeing what the other says of them."""
        council, said = draft.council, [body for _at, body in draft.said]
        jobs = {by: {"schema": CRITIQUE_SCHEMA, "prompt": critique_prompt(
                    draft.request or "", said, council, by, OWN_QUESTIONS,
                    council["problems"][by])}
                for by in (0, 1) if council["heard"][by] is None}

        def keep(by: int, answer: dict) -> tuple[list[str], str]:
            points, problems = read_points(answer.get("points"), by, 0)
            questions, wrong = read_questions(answer.get("questions"), draft.asked, OWN_QUESTIONS)
            problems += wrong
            base = answer.get("base")
            if base not in ("A", "B", "neither") or (base == "B" and council["plans"][1] is None):
                problems.append("`base` must name a plan there is, or be `neither`.")
            if not problems:
                council["heard"][by] = {"base": base, "why": _line(answer.get("why")),
                                        "points": points, "questions": questions}
                self.note(request, f"planner {LETTERS[by]} raised {len(points)} point(s)")
            return problems, ""

        moved = self.together(request, draft, view, jobs, keep) if jobs else True
        if request.state == st.R_STOPPED or None in council["heard"]:
            return moved
        # Planner A first, whoever was done first, so that a repeated step gives the same.
        council["views"] = [{"base": h["base"], "why": h["why"]} for h in council["heard"]]
        council["points"] = [{**point, "id": f"P{n}"} for n, point in enumerate(
            (p for h in council["heard"] for p in h["points"]), 1)]
        asked: dict[str, dict] = {}
        for question in (q for h in council["heard"] for q in h["questions"]):
            asked.setdefault(question["question"].casefold(), question)
        council["questions"] = list(asked.values())
        if not council["points"] and not council["questions"] \
                and all(v["base"] == "A" for v in council["views"]):
            return self.council_ends(request, draft)  # nothing to change in A's plan
        return self.council_moves(request, draft, "both planners have criticised the plans",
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
                                others=self.other_plans(request) or None,
                                stage=self.stage_note(request))
        result = self.planning_run(request, view, "council", JOBS[by],
                                   f"planner {LETTERS[by]}", prompt=prompt,
                                   schema=turn_schema(outcomes, self.plan_schema(request)),
                                   outcomes=outcomes)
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
        if outcome == "sign" or (shared and self.shaped(request, answer) == draft.plan):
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
