"""The owner on the request itself: answering the planner, changing their mind before
Gate 1, and starting a stopped request again."""

from __future__ import annotations

import pytest

from factory import store as st
from factory.asking import question_list, read_answers
from factory.contract import load_contract
from factory.plan import load_plan
from factory.planning import Draft
from fakes import World, write
from test_pipeline import C1, C1_PATH, C2, FORM, GOOD, PLAN, ROW_C1, ROW_C2, SLUG, request, touches

INTEGERS = {"question": "Integers only?", "options": ["yes", "no"], "default": "yes",
            "blocking": True}
SIGN = {"question": "Which sign?", "options": ["plus", "minus", "either"], "default": "either",
        "blocking": True}
ASKS = {**PLAN, "questions": [INTEGERS, SIGN]}
ASKED = (7, "decision-needed")


@pytest.fixture
def world(fx, tmp_path) -> World:
    world = World(fx, tmp_path, feature=False)
    world.hub.file(7, "Add cube", FORM.format(kind="feature"))
    world.agents.tasks = {"plan": [PLAN] * 4, "acceptance": [write({C1_PATH: C1})] * 4}
    return world


def plans(world: World) -> list[str]:
    return [call["prompt"] for call in world.agents.calls("plan")]


def say(world: World, number: int, text: str) -> None:
    world.hub.say(number, text)
    world.run()


# -- reading a reply ---------------------------------------------------------------------


@pytest.mark.parametrize("texts, picked", [
    (["defaults"], [0, 2]), (["Default."], [0, 2]), (["`defaults`"], [0, 2]),
    (["1b 2a"], [1, 0]), (["1B, 2A"], [1, 0]), (["1. b\n2. (a)"], [1, 0]), (["2a"], [0, 0]),
    (["- 1b\n- 2c"], [1, 2]), (["> 1. Integers only?\n\n1b"], [1, 2]),
    (["1b", "1a"], [0, 2]),  # the later pick counts
    (["1b 2d"], None), (["3a"], None), (["0a"], None), (["1b but only for cubes"], None),
    (["1 apple"], None), (["Integers, yes."], None), (["b"], None), ([], None),
    (["defaults", "and be quick"], None), (["> 1b"], None)])
def test_picks_and_defaults_are_read_by_code_and_anything_else_is_not(texts, picked):
    assert read_answers(texts, [INTEGERS, SIGN]) == picked


def test_one_question_can_be_answered_with_the_letter_alone():
    assert read_answers(["b"], [INTEGERS]) == [1] and read_answers(["c"], [INTEGERS]) is None


def test_a_default_that_is_not_among_the_options_is_offered_first():
    odd = {**INTEGERS, "default": "floats"}
    assert question_list([odd]) == ("1. Integers only?\n   - (a) floats **(default)**\n"
                                    "   - (b) yes\n   - (c) no")
    assert read_answers(["defaults"], [odd]) == [0]


# -- questions ---------------------------------------------------------------------------


def test_questions_that_change_the_plan_are_asked_on_the_issue_before_any_check(world):
    world.agents.tasks["plan"] = [ASKS]
    world.run()
    assert request(world).state == st.R_QUESTIONS and ASKED in world.hub.labels
    said = world.hub.said(7)
    assert "Reply like `1b 2a`, in words, or `defaults`." in said
    assert "1. Integers only?\n   - (a) yes **(default)**\n   - (b) no\n2. Which sign?" in said
    assert not world.agents.calls("acceptance") and not world.hub.pulls
    world.run()
    assert len(plans(world)) == 1 and said == world.hub.said(7)  # it waits, and asks once


def test_taking_the_defaults_runs_no_agent_and_the_brief_says_what_was_chosen(world):
    world.agents.tasks["plan"] = [ASKS]
    world.run()
    say(world, 7, "defaults")
    assert request(world).state == st.R_BRIEF and len(plans(world)) == 1
    assert touches(world) == ["answer"] and ASKED not in world.hub.labels
    assert "Taken: 1a, 2c." in world.hub.said(7)
    body = world.hub.bodies[request(world).brief_pr]
    assert "## Your answers\n\n- Integers only? **yes.**\n- Which sign? **either.**" in body
    assert "defaults taken" not in body


def test_another_answer_goes_to_the_planner_and_is_never_forgotten(world):
    world.agents.tasks["plan"] = [ASKS, PLAN, PLAN]
    world.run()
    say(world, 7, "1b")
    assert request(world).state == st.R_BRIEF
    assert "Taken: 1b, 2c. Revising the plan." in world.hub.said(7)
    assert "Integers only? The owner chose: no" in plans(world)[1]
    assert "- Integers only? **no.**" in world.hub.bodies[request(world).brief_pr]
    say(world, request(world).brief_pr, "Use fewer words.")
    # A later planner still sees the answer, apart from what is new.
    assert "Integers only? The owner chose: no" in plans(world)[2].split("<said>")[1]
    assert "Use fewer words." in plans(world)[2].split("<comments>")[1]
    assert "- Integers only? **no.**" in world.hub.bodies[request(world).brief_pr]


def test_an_answer_in_words_reaches_the_planner_with_the_questions(world):
    world.agents.tasks["plan"] = [ASKS, PLAN]
    world.run()
    say(world, 7, "Integers, and I do not mind about the sign.")
    assert request(world).state == st.R_BRIEF
    assert "(b) no" in plans(world)[1] and "I do not mind about the sign." in plans(world)[1]
    assert "- Integers only? / Which sign? **Integers, and I do not mind about the sign.**" \
        in world.hub.bodies[request(world).brief_pr]


def test_a_second_round_of_questions_waits_for_its_own_answer(world):
    world.agents.tasks["plan"] = [
        {**PLAN, "questions": [INTEGERS]}, {**PLAN, "questions": [INTEGERS, SIGN]}, PLAN]
    world.run()
    say(world, 7, "b")
    assert request(world).state == st.R_QUESTIONS and len(plans(world)) == 2
    # What was answered is not asked again, though the planner marked it again.
    assert "1. Which sign?" in world.hub.said(7)
    say(world, 7, "1a")
    assert request(world).state == st.R_BRIEF and "Integers only? The owner chose: no" \
        in plans(world)[2]
    assert touches(world) == ["answer", "answer"]


def test_a_question_that_changes_nothing_waits_in_the_brief(world):
    world.agents.tasks["plan"] = [{**PLAN, "questions": [{**INTEGERS, "blocking": False}]}]
    world.run()
    assert request(world).state == st.R_BRIEF
    assert "Integers only? Options: yes; no. **Default taken: yes.**" \
        in world.hub.bodies[request(world).brief_pr]


# -- changing one's mind -----------------------------------------------------------------


def test_a_comment_made_before_the_plan_is_part_of_the_request(world):
    world.hub.say(7, "Negative numbers too.")
    world.run()
    assert request(world).state == st.R_BRIEF and len(plans(world)) == 1
    assert "Negative numbers too." in plans(world)[0] and touches(world) == []


def test_a_comment_while_checks_are_written_revises_the_plan_and_keeps_the_checks(world):
    def written(worktree):
        write({C1_PATH: C1})(worktree)
        world.hub.say(7, "Also check that cube 2 is 8.")

    world.agents.tasks["plan"] = [PLAN, {**PLAN, "rows": [ROW_C1, ROW_C2]}]
    world.agents.tasks["acceptance"] = [written, write({"tests/acceptance/test_c2.sh": C2})]
    world.run()
    assert request(world).state == st.R_BRIEF and len(plans(world)) == 2
    assert "Also check that cube 2 is 8." in plans(world)[1]
    assert "### Row C1" not in world.agents.calls("acceptance")[1]["prompt"]
    assert world.hub.said(7).count("Revising the plan.") == 1 and touches(world) == ["revision"]


def test_a_comment_on_the_issue_revises_an_open_brief(world):
    world.run()
    brief = request(world).brief_pr
    say(world, 7, "Say more about zero.")
    assert request(world).state == st.R_BRIEF and request(world).brief_pr == brief
    assert "Say more about zero." in plans(world)[1] and touches(world) == ["revision"]
    assert "Revising the brief." in world.hub.said(7)
    world.run()
    assert len(plans(world)) == 2  # acted on once


def test_an_edit_of_the_request_revises_an_open_brief(world):
    world.run()
    world.hub.issues[7]["body"] = world.hub.issues[7]["body"].replace("a cube", "a fast cube")
    world.run()
    assert len(plans(world)) == 2 and "Add a fast cube function." in plans(world)[1]
    assert "The owner edited the request." in plans(world)[1]


def test_the_owners_last_word_counts_whether_a_comment_or_an_approval(world):
    world.agents.tasks["plan"] = [PLAN, {**PLAN, "summary": "Adds a cube function. 0 gives 0."}]
    world.run()
    brief = request(world).brief_pr
    world.approve(brief)
    say(world, 7, "Wait: say more about zero.")
    assert request(world).state == st.R_BRIEF and len(plans(world)) == 2
    world.agents.builds = [GOOD]
    world.hub.say(brief, "Good.")
    world.hub.say(7, "I like it.")
    world.approve(brief)
    world.run()
    assert request(world).state == st.R_ACCEPTANCE and len(plans(world)) == 2


def test_a_builder_reads_the_request_the_approved_plan_was_made_from(world):
    world.run()
    world.approve(request(world).brief_pr)
    world.agents.builds = [GOOD]
    gate = world.gate

    def edited(target, number):  # after the owner's approval, before the build
        world.hub.issues[7]["body"] = FORM.format(kind="feature").replace("a cube", "a sphere")
        return gate(target, number)

    world.daemon._gate = edited
    world.run()
    built = world.agents.build_calls[0]["prompt"]
    assert "Add a cube function." in built and "sphere" not in built


@pytest.mark.parametrize("first, state", [(ASKS, st.R_QUESTIONS), (PLAN, st.R_BRIEF)])
def test_closing_the_issue_stops_the_request_and_withdraws_its_brief(world, first, state):
    world.agents.tasks["plan"] = [first]
    world.run()
    assert request(world).state == state
    world.hub.close_issue(7)
    world.run()
    assert request(world).state == st.R_STOPPED
    assert request(world).note == "the request was closed"
    assert world.hub.closed == set(world.hub.pulls)


# -- starting again ----------------------------------------------------------------------


def test_a_comment_starts_a_declined_request_again_with_what_it_says(world):
    world.agents.tasks["plan"] = [{"outcome": "decline", "reason": "No shell here."}, PLAN]
    world.run()
    assert request(world).state == st.R_STOPPED and ASKED in world.hub.labels
    assert "Comment `retry`, or what to change, to start it again." in world.hub.said(7)
    world.run()
    assert len(plans(world)) == 1  # nothing starts it but the owner
    say(world, 7, "There is one: src/calc.")
    assert request(world).state == st.R_BRIEF and ASKED not in world.hub.labels
    assert "There is one: src/calc." in plans(world)[1] and touches(world) == ["reply"]


def test_retry_resumes_a_stopped_request_without_planning_again(world):
    world.agents.tasks["acceptance"] = []
    world.run()
    assert request(world).state == st.R_STOPPED
    world.agents.tasks["acceptance"] = [write({C1_PATH: C1})]
    say(world, 7, "Retry")
    assert request(world).state == st.R_BRIEF and len(plans(world)) == 1


def test_after_gate_1_only_retry_starts_a_stopped_request_again(world):
    world.run()
    world.approve(request(world).brief_pr)
    world.agents.builds = [GOOD]
    world.run()
    stopped = request(world)
    world.daemon.stop_request(stopped, "The trunk conflicts.")
    world.run()
    assert "The trunk conflicts.\n\nComment `retry` to start it again." in world.hub.said(7)
    say(world, 7, "I will look at it tomorrow.")
    assert request(world).state == st.R_STOPPED
    world.agents.tasks["plan"] = [{"outcome": "reply", "reply": "Good luck."}]
    say(world, 7, "`retry`")
    assert request(world).state == st.R_ACCEPTANCE
    assert "Good luck." in world.hub.said(7)  # what was written meanwhile was read too


def test_a_request_refused_as_filed_is_taken_on_once_it_is_corrected(world):
    world.hub.issues[7]["body"] = FORM.format(kind="survey")
    world.run()
    assert request(world).state == st.R_STOPPED and "Edit it to name one of" in world.hub.said(7)
    say(world, 7, "It is a feature.")
    assert request(world).state == st.R_STOPPED and not plans(world)
    world.hub.issues[7]["body"] = FORM.format(kind="feature")
    world.run()
    assert request(world).state == st.R_BRIEF and ASKED not in world.hub.labels


def test_words_from_before_the_factory_listened_do_not_start_anything(world):
    """A request stopped by an earlier version has no record of what was heard."""
    world.agents.tasks["plan"] = [{"outcome": "decline", "reason": "No."}, PLAN]
    world.run()
    world.store.set_mark(f"heard:fix/{SLUG}", None)
    world.hub.words.append((7, "2025-12-31T00:00:00Z", "An old remark."))
    world.run()
    assert request(world).state == st.R_STOPPED
    say(world, 7, "retry")
    assert request(world).state == st.R_BRIEF


# -- on disk -----------------------------------------------------------------------------


def test_a_draft_kept_by_an_earlier_version_still_holds_the_owners_comment(tmp_path):
    (tmp_path / "d.json").write_text('{"previous": {"rows": []}, "comments": "Say more."}')
    assert Draft(tmp_path / "d.json").comments == [["", "Say more."]]


def test_a_plan_with_answers_is_one_the_gate_reads(world):
    world.agents.tasks["plan"] = [ASKS]
    world.run()
    say(world, 7, "defaults")
    branch = f"work/{SLUG}/brief"
    plan = load_plan(world.read(branch, f"specs/{SLUG}/plan.yaml"), SLUG,
                     load_contract(world.read("trunk", ".factory/repo.yaml")))
    assert [(a.question, a.answer) for a in plan.answers] == \
        [("Integers only?", "yes"), ("Which sign?", "either")] and plan.questions == ()
