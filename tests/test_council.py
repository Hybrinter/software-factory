"""The planning council: when a second planner is asked, how agreement is counted, and what
reaches the owner."""

from __future__ import annotations

import pytest

from factory import council
from factory import store as st
from factory.contract import load_contract
from factory.plan import load_plan
from factory.planning import normalise
from fakes import World, write
from test_pipeline import C1, C1_PATH, FORM, PLAN, ROW_C1, SLUG, request, touches

POINT = {"question": "What is cube 0?", "options": ["an error", "0"], "choice": "0",
         "reason": "Zero has a cube."}
OTHER = {"question": "Which name?", "options": ["cube", "pow3"], "choice": "pow3",
         "reason": "Shorter."}


def raised(*points: dict, accepted: tuple[str, ...] = ()) -> dict:
    return {"points": list(points), "accepted": list(accepted)}


def answered(*choices: str, **plan) -> dict:
    return {**PLAN, **plan, "points": [{"id": f"P{n}", "choice": choice, "reason": f"Mine {n}."}
                                       for n, choice in enumerate(choices, 1)]}


def votes(**choices: str) -> dict:
    return {"votes": [{"id": k, "choice": v, "reason": f"Again {k}."} for k, v in choices.items()]}


@pytest.fixture
def world(fx, tmp_path) -> World:
    world = World(fx, tmp_path, feature=False)
    world.hub.file(7, "Add cube", FORM.format(kind="feature") + "\n### Council\n\nalways\n")
    world.agents.tasks = {"plan": [PLAN], "acceptance": [write({C1_PATH: C1})] * 3}
    return world


def ran(world: World) -> list[str]:
    return [call["job"] for call in world.agents.task_calls if call["job"] in ("plan", "council")]


def council_prompts(world: World) -> list[str]:
    return [call["prompt"] for call in world.agents.calls("council")]


# -- when ----------------------------------------------------------------------------------


@pytest.mark.parametrize("change, kind, asked, meets", [
    ({}, "feature", "auto", False), ({}, "feature", "always", True),
    ({"rows": [ROW_C1] * 7}, "feature", "auto", True),
    ({"rows": [ROW_C1] * 7}, "feature", "never", False),
    ({"rows": [ROW_C1] * 6}, "feature", "auto", False),
    ({"questions": [{"question": "?", "default": "a"}] * 3}, "feature", "auto", True),
    ({"components": PLAN["components"] * 4}, "feature", "auto", True),
    ({}, "analysis", "auto", True),
    ({"blast_radius": {"dependencies": ["numpy"]}}, "feature", "auto", True),
    ({"blast_radius": {"changed_tests": ["tests/a.sh"]}}, "refactor", "auto", True),
    ({"blast_radius": {"deleted": ["src/a.sh"]}}, "refactor", "auto", False)])
def test_code_decides_when_a_second_planner_is_asked(change, kind, asked, meets):
    assert council.wanted(normalise({**PLAN, **change}), kind, asked) is meets


def test_a_small_clear_request_is_planned_once(world):
    world.hub.issues[7]["body"] = FORM.format(kind="feature")
    world.run()
    assert request(world).state == st.R_BRIEF and ran(world) == ["plan"]


# -- agreement -----------------------------------------------------------------------------


def test_a_second_planner_without_points_costs_two_runs_and_the_plan_stands(world):
    world.run()
    assert request(world).state == st.R_BRIEF and ran(world) == ["plan", "council", "council"]
    blind, seeing = council_prompts(world)
    assert "Add a cube function." in blind and "Adds a cube function." not in blind
    assert "Adds a cube function." in seeing
    assert {call["harness"] for call in world.agents.calls("council")} == {"agy"}
    assert "two planners" not in world.hub.bodies[request(world).brief_pr]
    world.hub.say(request(world).brief_pr, "Say more.")
    world.agents.tasks["plan"] = [PLAN]
    world.run()
    assert ran(world).count("council") == 2  # it meets once


def test_points_the_planner_takes_are_built_and_listed_in_the_brief(world):
    world.agents.tasks["council"] = [PLAN, raised(POINT, OTHER)]
    world.agents.tasks["plan"].append(answered("0", "pow3", summary="Zero gives zero."))
    world.run()
    assert request(world).state == st.R_BRIEF
    assert ran(world) == ["plan", "council", "council", "plan"]
    asked = world.agents.calls("plan")[1]["prompt"]
    assert "### P1: What is cube 0?" in asked and "Zero has a cube." in asked
    body = world.hub.bodies[request(world).brief_pr]
    assert "Zero gives zero." in body
    assert "## Settled between the two planners\n\n- What is cube 0? **0.**" in body
    plan = load_plan(world.read(f"work/{SLUG}/brief", f"specs/{SLUG}/plan.yaml"), SLUG,
                     load_contract(world.read("trunk", ".factory/repo.yaml")))
    assert [a.answer for a in plan.settled] == ["0", "pow3"]


def test_a_point_the_second_planner_gives_up_is_settled(world):
    world.agents.tasks["council"] = [PLAN, raised(POINT, OTHER), votes(P2="cube")]
    world.agents.tasks["plan"].append(answered("0", "cube"))
    world.run()
    assert request(world).state == st.R_BRIEF and ran(world).count("council") == 3
    assert "Mine 2." in council_prompts(world)[2] and "P1" not in council_prompts(world)[2]
    assert "- Which name? **cube.**" in world.hub.bodies[request(world).brief_pr]


def test_what_stays_open_is_asked_with_both_reasons_before_any_check(world):
    world.agents.tasks["council"] = [PLAN, raised(POINT, OTHER), votes(P2="pow3")]
    world.agents.tasks["plan"].append(answered("0", "cube"))
    world.run()
    assert request(world).state == st.R_QUESTIONS and not world.agents.calls("acceptance")
    assert ("1. Which name?\n   - (a) cube **(default)**\n   - (b) pow3\n"
            "   - Claude chose a: Mine 2.\n   - Gemini chose b: Again P2.") in world.hub.said(7)
    world.hub.say(7, "defaults")
    world.run()
    assert request(world).state == st.R_BRIEF and len(world.agents.calls("plan")) == 2
    body = world.hub.bodies[request(world).brief_pr]
    assert "## Your answers\n\n- Which name? **cube.**" in body and "What is cube 0? **0.**" in body
    assert touches(world) == ["answer"]


def test_the_owners_other_choice_goes_to_the_planner_alone(world):
    world.agents.tasks["council"] = [PLAN, raised(OTHER), votes(P1="pow3")]
    world.agents.tasks["plan"] += [answered("cube"), PLAN]
    world.run()
    world.hub.say(7, "b")
    world.run()
    assert request(world).state == st.R_BRIEF
    assert ran(world) == ["plan", "council", "council", "plan", "council", "plan"]
    assert "Which name? The owner chose: pow3" in world.agents.calls("plan")[2]["prompt"]


def test_a_second_planner_who_would_decline_makes_that_the_point(world):
    world.agents.tasks["council"] = [{"outcome": "decline", "reason": "There is no shell."}]
    world.agents.tasks["plan"].append({"outcome": "decline", "reason": "True: no shell."})
    world.run()
    assert request(world).state == st.R_STOPPED and "True: no shell." in world.hub.said(7)
    assert "There is no shell." in world.agents.calls("plan")[1]["prompt"]


# -- what code holds them to ------------------------------------------------------------------


def test_every_difference_code_finds_must_be_accounted_for(world):
    rival = {**PLAN, "components": [{**PLAN["components"][0], "paths": ["src/calc/c.sh"]}],
             "blast_radius": {"dependencies": ["bc"]}}
    world.agents.tasks["council"] = [
        rival, raised(accepted=("D1",)), raised(accepted=("D1", "D2"))]
    world.run()
    assert request(world).state == st.R_BRIEF
    first, again = council_prompts(world)[1:]
    assert "- D1: paths: only the first plan has `src/calc/cube.sh`; only the second has " \
        "`src/calc/c.sh`" in first and "- D2: new dependencies: only the second has `bc`" in first
    assert "Nothing was said of D2." in again


def test_thresholds_are_compared_by_their_numbers():
    one = normalise({**PLAN, "rows": [{**ROW_C1, "threshold": "within 0.2"}]})
    two = normalise({**PLAN, "rows": [{**ROW_C1, "threshold": "at most 0.25 off"}]})
    assert "`0.2`; only the second has `0.25`" in council.differences(one, two)["D1"]
    same = normalise({**PLAN, "rows": [{**ROW_C1, "threshold": "0.2 at most"}]})
    assert council.differences(one, same) == {}


def test_a_point_needs_its_own_option_and_one_that_agrees_is_dropped():
    points, problems = council.read_points(raised({**POINT, "choice": "seven"}), {})
    assert "one of them, word for word" in problems[0] and not points
    assert council.read_points(raised({**POINT, "choice": "An error."}), {}) == ([], [])
    many = [{**POINT, "question": f"Q{n}?"} for n in range(7)]
    assert "at most 6" in council.read_points(raised(*many), {})[1][0]


def test_a_planner_that_skips_a_point_is_asked_again(world):
    world.agents.tasks["council"] = [PLAN, raised(POINT)]
    world.agents.tasks["plan"] += [answered(), answered("0")]
    world.run()
    assert request(world).state == st.R_BRIEF
    again = world.agents.calls("plan")[2]["prompt"]
    assert "Point P1 needs a `choice`" in again and "### P1: What is cube 0?" in again


def test_a_comment_while_the_council_sits_starts_it_again_on_the_new_plan(world):
    def objects(kw):
        world.hub.say(7, "Zero gives zero.")
        return raised(POINT)

    world.agents.tasks["council"] = [PLAN, objects]
    world.agents.tasks["plan"].append(PLAN)
    world.run()
    assert request(world).state == st.R_BRIEF
    assert ran(world) == ["plan", "council", "council", "plan", "council", "council"]
    assert "Zero gives zero." in council_prompts(world)[2]


def test_googles_limit_makes_the_council_wait(world):
    world.store.park("agy", 4e9, "used up")
    world.run()
    assert request(world).state == st.R_DRAFTING and ran(world) == ["plan"]
