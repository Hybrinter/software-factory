"""The planning council: who asks for one, what its turns may do, how agreement is reached,
and what reaches the owner."""

from __future__ import annotations

import re
import threading
import time

import pytest

from factory import council, intake
from factory import store as st
from factory.agents import AgentResult
from factory.contract import load_contract
from factory.plan import load_plan
from fakes import World, write
from test_pipeline import C1, C1_PATH, FORM, PLAN, SLUG, request, touches

BOX = "\n### Council\n\n- [{}] Plan this with a council\n"
ZERO = {"of": "both", "what": "No row covers zero.", "why": "Zero has a cube."}
NAME = {"of": "A", "what": "The name is long.", "why": "It is typed often."}
ASK = {"question": "Which name?", "options": ["cube", "pow3"], "default": "cube"}
SIGN = {"outcome": "sign"}
OPEN = {"question": "Cover zero?", "options": ["no", "yes"], "choice": "yes",
        "why": "It is free.", "about": "P1"}


def view(*points: dict, base: str = "A", questions: tuple[dict, ...] = ()) -> dict:
    return {"base": base, "why": f"Why {base}.", "points": list(points),
            "questions": list(questions)}


def shared(summary: str, *points: dict, taken: str = "", refused: str = "", **plan) -> dict:
    """A turn that writes the shared plan. `taken` and `refused` name points by number."""
    replies = [{"id": f"P{n}", "taken": n in taken, "why": f"Reply {n}."} for n in taken + refused]
    return {**PLAN, **plan, "summary": summary, "replies": replies, "points": list(points)}


@pytest.fixture
def world(fx, tmp_path) -> World:
    world = World(fx, tmp_path, feature=False)
    world.hub.file(7, "Add cube", FORM.format(kind="feature") + BOX.format("x"))
    world.agents.tasks = {"acceptance": [write({C1_PATH: C1})] * 5}
    return world


def scripts(world: World, a: list, b: list) -> None:
    """What planner A and planner B answer, each after its own first plan."""
    world.agents.tasks["plan"], world.agents.tasks["council"] = [PLAN, *a], [PLAN, *b]


def ran(world: World) -> str:
    """Whose runs there were. Those of the two that go at once are given as `AB`, whichever
    of them started first."""
    order = "".join({"plan": "A", "council": "B"}.get(call["job"], "")
                    for call in world.agents.task_calls)
    for at in (0, 2):
        if order[at:at + 2] == "BA":
            order = order[:at] + "AB" + order[at + 2:]
    return order


def prompts(world: World, job: str) -> list[str]:
    return [call["prompt"] for call in world.agents.calls(job)]


def brief(world: World) -> str:
    assert request(world).state == st.R_BRIEF, request(world).note
    return world.hub.bodies[request(world).brief_pr]


# -- who asks for one ----------------------------------------------------------------------


@pytest.mark.parametrize("body, called", [
    (BOX.format("x"), True), (BOX.format("X"), True), (BOX.format(" "), False), ("", False),
    ("\n### Why\n\n- [x] A list of my own\n", False)])
def test_only_the_box_on_the_request_calls_a_council(body, called):
    issue = {"number": 7, "title": "T", "body": "### What\n\nA thing.\n" + body}
    assert intake.parse_request(issue).council is called


def test_a_request_without_the_box_is_planned_once_however_large(world):
    world.hub.issues[7]["body"] = FORM.format(kind="feature") + BOX.format(" ")
    world.agents.tasks["plan"] = [{**PLAN, "questions": [ASK] * 5}]
    world.run()
    assert request(world).state == st.R_BRIEF and ran(world) == "A"


def test_the_box_can_be_ticked_when_the_brief_is_there(world):
    world.hub.issues[7]["body"] = FORM.format(kind="feature")
    scripts(world, [view(ZERO), shared("Zero too.", taken="1")], [view(), SIGN])
    world.run()
    assert ran(world) == "A" and "Zero too." not in brief(world)
    world.hub.issues[7]["body"] += BOX.format("x")
    world.run()
    assert ran(world) == "ABABAB" and "Zero too." in brief(world)
    assert "A council is planning this." in world.hub.said(7)
    assert len(world.agents.calls("acceptance")) == 1  # its row did not change


def test_unticking_the_box_ends_the_council_and_keeps_the_plan(world):
    def untick(kw):
        world.hub.issues[7]["body"] = FORM.format(kind="feature") + BOX.format(" ")
        return shared("One.", taken="1")

    scripts(world, [view(ZERO), untick], [view()])
    world.run()
    assert ran(world) == "ABABA" and "One." in brief(world)


# -- agreement -----------------------------------------------------------------------------


def test_a_plan_neither_finds_fault_with_is_signed_after_the_criticism(world):
    scripts(world, [view()], [view()])
    world.run()
    assert ran(world) == "ABAB" and "set aside" not in brief(world)
    blind = prompts(world, "council")[0]
    assert "Add a cube function." in blind and "Adds a cube function." not in blind
    assert "ouncil" not in blind
    assert {call["harness"] for call in world.agents.calls("council")} == {"agy"}


def test_the_planners_revise_one_plan_until_one_signs_what_the_other_wrote(world):
    scripts(world, [view(ZERO), shared("First.", taken="1", refused="2"), SIGN],
            [view(NAME), shared("Second.", {"what": "No error.", "why": "Text has no cube."})])
    world.run()
    assert ran(world) == "ABABABA" and "Second." in brief(world)
    wrote, read = prompts(world, "plan")[2], prompts(world, "council")[2]
    assert "There is no shared plan yet." in wrote and wrote.count("**Open.**") == 2
    assert "Planner A wrote it and has signed it." in read and "First." in read
    assert "Not taken. Reply 2." in read and "After this turn there are 2 left." in read
    assert "- P3, planner B of the shared plan: No error." in prompts(world, "plan")[3]
    assert ("## Raised by a planner and set aside\n\n- Gemini: The name is long. **Reply 2.**"
            in brief(world))
    plan = load_plan(world.read(f"work/{SLUG}/brief", f"specs/{SLUG}/plan.yaml"), SLUG,
                     load_contract(world.read("trunk", ".factory/repo.yaml")))
    assert [a.answer for a in plan.set_aside] == ["Reply 2."]
    world.hub.say(request(world).brief_pr, "Say more.")
    world.agents.tasks["plan"] = [PLAN]
    world.run()
    assert ran(world) == "ABABABAA" and "set aside" not in brief(world)  # it meets once


def test_neither_planner_is_shown_what_the_other_said_before_it_speaks(world):
    scripts(world, [view(ZERO, questions=(ASK,)), PLAN], [view(NAME)])
    world.run()
    for job, name in (("plan", "A"), ("council", "B")):
        seen = prompts(world, job)[1]
        assert f"You are planner {name}" in seen and "at most 3" in seen
        assert not any(said in seen for said in ("No row covers zero.", "The name is long.",
                                                 "Which name?"))


def test_the_planners_plan_and_criticise_at_the_same_time(world):
    """Each waits inside its run for the other to be in its own: one after the other would
    never get past the barrier."""
    both = threading.Barrier(2, timeout=10)

    def at_once(answer: dict):
        def script(_kw):
            both.wait()
            return answer
        return script

    world.agents.tasks["plan"] = [at_once(PLAN), at_once(view(ZERO)), shared("One.", taken="1")]
    world.agents.tasks["council"] = [at_once(PLAN), at_once(view()), SIGN]
    world.run()
    assert ran(world) == "ABABAB" and "One." in brief(world)
    planning = [r for r in world.store.runs("fix", SLUG) if r["stage"] in ("plan", "council")]
    assert [r["stage"] for r in planning] == ["council"] * 6  # both sit on it, as the page says
    assert sorted(r["harness"] for r in planning) == ["agy"] * 3 + ["claude"] * 3


@pytest.mark.parametrize("first", [0, 1])
def test_the_order_they_finish_in_changes_nothing(world, first):
    done = [threading.Event(), threading.Event()]

    def ends(by: int, answer: dict):
        def script(_kw):
            if by != first:
                done[first].wait(10)
                time.sleep(0.05)
            done[by].set()
            return answer
        return script

    scripts(world, [ends(0, view(ZERO, questions=(ASK,)))],
            [ends(1, view(NAME, questions=({**ASK, "question": "which name?"},)))])
    world.run()
    now = world.daemon.draft(request(world)).council
    assert [(p["id"], p["by"]) for p in now["points"]] == [("P1", 0), ("P2", 1)]
    assert [q["question"] for q in now["questions"]] == ["Which name?"]  # asked once


def test_one_planners_failure_does_not_repeat_the_others_run(world):
    failed = AgentResult("agy", "neon", failure="timeout", summary="too long")
    world.agents.tasks["plan"] = [PLAN, view(ZERO), shared("One.", taken="1")]
    world.agents.tasks["council"] = [failed, PLAN, failed, view(), SIGN]
    world.run()
    jobs = [call["job"] for call in world.agents.task_calls]
    assert jobs.count("plan") == 3 and jobs.count("council") == 5 and "One." in brief(world)


def test_a_first_plan_with_problems_is_sent_back_to_its_planner_alone(world):
    world.agents.tasks["plan"] = [{**PLAN, "rows": []}, PLAN, view()]
    world.run()
    assert "needs at least one acceptance row" in prompts(world, "plan")[1]
    assert len(prompts(world, "council")) == 2 and "Cube" in brief(world)


@pytest.mark.parametrize("bases, writer", [
    (("A", "A"), 0), (("B", "B"), 1), (("A", "B"), 0), (("B", "A"), 0), (("A", "neither"), 1),
    (("neither", "B"), 0), (("neither", "neither"), 0)])
def test_the_shared_plan_starts_with_whoever_has_the_direction(bases, writer):
    assert council.first_writer([{"base": base} for base in bases]) == writer


def test_a_planner_can_throw_out_both_plans_and_write_another(world):
    other = {"components": [{**PLAN["components"][0], "purpose": "A table of cubes."}]}
    scripts(world, [view(), SIGN], [view(base="neither"), shared("A table instead.", **other)])
    world.run()
    assert ran(world) == "ABABBA" and "A table instead." in brief(world)
    assert "Planner B: neither. Why neither." in prompts(world, "plan")[2]


def test_giving_back_the_same_plan_is_signing_it(world):
    scripts(world, [view(ZERO), shared("One.", taken="1")], [view(), shared("One.")])
    world.run()
    assert ran(world) == "ABABAB" and "One." in brief(world)


def test_a_second_planner_who_would_decline_is_heard_and_not_obeyed(world):
    scripts(world, [view(), shared("It has one.", refused="1")], [view(ZERO), SIGN])
    world.agents.tasks["council"][0] = {"outcome": "decline", "reason": "There is no shell."}
    world.run()
    assert "said this cannot be done here: There is no shell." in prompts(world, "plan")[1]
    assert "It has one." in brief(world)


# -- stopping to ask -------------------------------------------------------------------------


def test_what_both_would_ask_is_asked_at_once_before_the_shared_plan(world):
    other = {"question": "Zero?", "options": ["yes", "no"], "default": "yes"}
    scripts(world, [view(questions=(ASK,)), shared("pow3 it is.")],
            [view(questions=(other, ASK)), SIGN])
    world.run()
    assert request(world).state == st.R_QUESTIONS and ran(world) == "ABAB"
    assert "1. Which name?" in world.hub.said(7) and "2. Zero?" in world.hub.said(7)
    assert world.hub.said(7).count("Which name?") == 1
    world.hub.say(7, "1b")
    world.run()
    assert "Which name? The owner chose: pow3" in prompts(world, "plan")[2]
    assert "Which name? The owner chose: pow3" in prompts(world, "council")[2]
    assert ran(world) == "ABABAB" and "- Which name? **pow3.**" in brief(world)
    assert "Taken: 1b, 2a. Both planners will read it." in world.hub.said(7)


def test_a_planner_stops_in_its_turn_to_ask_and_takes_the_turn_again(world):
    scripts(world, [view(ZERO), shared("One.", taken="1")],
            [view(), {"outcome": "ask", "questions": [ASK]}, SIGN])
    world.run()
    assert request(world).state == st.R_QUESTIONS and ran(world) == "ABABAB"
    assert not world.agents.calls("acceptance")
    world.hub.say(7, "I would rather have a short name.")
    world.run()
    again = prompts(world, "council")[3]
    assert "I would rather have a short name." in again and "One." in again
    assert ran(world) == "ABABABB" and touches(world) == ["answer"]
    assert "I would rather have a short name." in brief(world)


def test_a_question_the_owner_has_answered_is_not_asked_again(world):
    ask = {"outcome": "ask", "questions": [ASK]}
    scripts(world, [view(questions=(ASK,)), ask, shared("One.")], [view(), SIGN])
    world.run()
    world.hub.say(7, "defaults")
    world.run()
    assert "There is no new question to ask." in prompts(world, "plan")[3]
    assert "One." in brief(world) and touches(world) == ["answer"]


def test_a_comment_reaches_both_planners_and_the_turns_start_again(world):
    def says(kw):
        world.hub.say(7, "Zero gives zero.")
        return shared("Three.", ZERO, taken="3")

    scripts(world, [view(ZERO), shared("One.", taken="1"), says, SIGN],
            [view(), shared("Two.", NAME), shared("Four.", NAME, taken="3"), SIGN])
    world.agents.tasks["council"][3]["replies"] = [{"id": "P3", "taken": True, "why": ""}]
    world.agents.tasks["plan"][3] = lambda kw: {**says(kw), "replies": [
        {"id": "P2", "taken": True, "why": ""}]}
    world.run()
    reader = prompts(world, "council")[3]
    assert "Zero gives zero." in reader and "After this turn there are 2 left." in reader
    assert ran(world) == "ABABABABA" and "Four." in brief(world)
    assert "Both planners will read it." in world.hub.said(7)


# -- no agreement ----------------------------------------------------------------------------


def split(world: World, last: dict) -> None:
    scripts(world, [view(ZERO), shared("One.", taken="1"), shared("Three.", ZERO, refused="2")],
            [view(), shared("Two.", ZERO), last])
    world.run()
    assert ran(world) == "ABABABAB" and "This is the last turn" in prompts(world, "council")[3]


def test_after_four_turns_the_owner_gets_the_plan_and_both_sides(world):
    split(world, {"outcome": "split", "open": [{**OPEN, "about": "P2"}]})
    assert request(world).state == st.R_QUESTIONS and not world.agents.calls("acceptance")
    assert ("1. Cover zero?\n   - (a) no **(default)**\n   - (b) yes\n"
            "   - Claude chose a: Reply 2.\n   - Gemini chose b: It is free.") in world.hub.said(7)
    world.hub.say(7, "defaults")
    world.run()
    assert ran(world) == "ABABABAB" and "Three." in brief(world)
    assert "- Cover zero? **no.**" in brief(world) and "set aside" not in brief(world)


def test_the_owners_other_choice_goes_to_the_planner_alone(world):
    split(world, {"outcome": "split", "open": [OPEN]})
    world.hub.say(7, "b")
    world.agents.tasks["plan"] = [{**PLAN, "summary": "Four."}]
    world.run()
    assert "Cover zero? The owner chose: yes" in prompts(world, "plan")[-1]
    assert ran(world) == "ABABABABA" and "Four." in brief(world)


# -- what code holds them to ------------------------------------------------------------------


def test_a_turn_that_leaves_a_point_open_is_refused(world):
    scripts(world, [view(ZERO), shared("One.", taken="1"), shared("Two.", taken="12")],
            [view(NAME), SIGN])
    world.run()
    again = prompts(world, "plan")[3]
    assert "Point P2 has no reply." in again and "One." in again and "Two." in brief(world)


def test_a_plan_is_not_replaced_without_a_reason(world):
    scripts(world, [view(ZERO), shared("One.", taken="1"), SIGN],
            [view(), shared("Two."), shared("Two.", NAME)])
    world.run()
    assert "without saying what was wrong" in prompts(world, "council")[3]
    assert "Two." in brief(world)


def test_a_shared_plan_is_checked_like_any_other(world):
    scripts(world, [view(ZERO), shared("One.", taken="1", rows=[]), shared("Two.", taken="1")],
            [view(), SIGN])
    world.run()
    assert "needs at least one acceptance row" in prompts(world, "plan")[3]
    assert "Two." in brief(world)


def test_refusing_a_point_takes_a_reason():
    point = {"id": "P1"}
    for reply, count in (({"taken": False, "why": ""}, 1), ({"taken": True, "why": ""}, 0),
                         ({"taken": False, "why": "No."}, 0)):
        assert len(council.read_replies([{"id": "P1", **reply}], [point])[1]) == count


def test_what_is_held_out_for_must_be_a_choice_the_owner_can_make():
    def wrong(**change) -> str:
        return " ".join(council.read_open([{**OPEN, **change}], [], ["Old?"], ("a", "b"))[1])

    assert not wrong()
    assert "another of them" in wrong(choice="no") and "another of them" in wrong(choice="7")
    assert "already answered" in wrong(question="Old?")
    assert "is empty" in council.read_open([], [], [], ("a", "b"))[1][0]


def test_a_base_must_be_a_plan_there_is(world):
    scripts(world, [view(base="B"), view(ZERO), shared("One.", taken="1")], [view(), SIGN])
    world.agents.tasks["council"][0] = {"outcome": "decline", "reason": "No."}
    world.run()
    assert "must name a plan there is" in prompts(world, "plan")[2] and "One." in brief(world)


def test_a_council_that_fails_stops_the_request_and_carries_on_where_it_was(world):
    scripts(world, [view(ZERO)] + [shared("One.")] * 3, [view()])
    world.run()
    assert request(world).state == st.R_STOPPED and ran(world) == "ABAB" + "A" * 3
    world.agents.tasks["plan"], world.agents.tasks["council"] = [shared("Two.", taken="1")], [SIGN]
    world.hub.say(7, "retry")
    world.run()
    assert ran(world) == "ABABAAAAB" and "Two." in brief(world)


def test_googles_limit_makes_the_council_wait(world):
    world.agents.tasks["plan"] = [PLAN]
    world.store.park("agy", 4e9, "used up")
    world.run()
    assert request(world).state == st.R_DRAFTING and ran(world) == "A"
    world.store.park("agy", 0, "over")
    world.agents.tasks["plan"] = [view()]
    world.run()
    assert request(world).state == st.R_BRIEF and len(world.agents.calls("plan")) == 2


def test_the_prompt_of_a_turn_offers_only_what_the_turn_can_do(world):
    split(world, SIGN)
    turns = [p[p.index("### Your turn"):].split("## Your answer")[0]
             for p in [prompts(world, "plan")[2], *prompts(world, "council")[2:]]]
    ends = [set(re.findall(r"`outcome: (\w+)`", turn)) for turn in turns]
    assert ends == [{"plan"}, {"sign", "plan"}, {"sign", "split"}]
    allowed = [call["outcomes"] for call in world.agents.calls("council")[2:]]
    assert allowed == [("sign", "plan", "ask"), ("sign", "split", "ask")]
