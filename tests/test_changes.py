"""What the owner asks for after approving the brief: heard on the request until the work
lands, worked out by the planner, and made by one pull request they approve."""

from __future__ import annotations

import pytest

from conftest import CUBE
from factory import store as st
from factory.sides import Workshop
from fakes import World, write
from test_pipeline import (
    AMEND,
    C1,
    C1_PATH,
    C1_WRONG,
    C2,
    FORM,
    GOOD,
    OBJECTION,
    OPTIONS,
    PLAN,
    ROW_C1,
    ROW_C2,
    SLUG,
    request,
    touches,
)

C2_PATH = ROW_C2["final"]
LOUD = "cube() { echo \"$(( $1 * $1 * $1 ))!\"; }\n"
C1_LOUD = '# C1\n. src/calc/cube.sh\n[ "$(cube 3)" = "27!" ]\n'
ADD = {**PLAN, "outcome": "change", "what": "Cube 2 is 8 as well.", "rows": [ROW_C1, ROW_C2],
       "instruction": "Say 8 for 2."}
SHOUT = {**PLAN, "outcome": "change", "what": "The cube is printed with a !",
         "rows": [{**ROW_C1, "statement": "cube 3 prints 27!"}], "instruction": "Print a !"}
DOUBLE = {"name": "double", "purpose": "Doubles", "paths": ["src/calc/dbl.sh"]}
ROW_D1 = {**ROW_C1, "id": "D1", "statement": "dbl 4 is 8", "component": "double",
          "final": "tests/acceptance/test_d1.sh"}
D1 = '# D1\n. src/calc/dbl.sh\n[ "$(dbl 4)" = 8 ]\n'
BOTH = {**PLAN, "rows": [ROW_C1, ROW_D1], "components": [*PLAN["components"], DOUBLE]}
BROKEN = write({"src/calc/cube.sh": "cube() { [ \"$1\" = 3 ] && echo 27; }\n"})


@pytest.fixture
def world(fx, tmp_path) -> World:
    world = World(fx, tmp_path, feature=False)
    world.hub.file(7, "Add cube", FORM.format(kind="feature"))
    world.agents.tasks = {"plan": [PLAN], "acceptance": [write({C1_PATH: C1})]}
    world.agents.builds = [GOOD]
    return world


def to_acceptance(world: World) -> int:
    world.run()
    world.approve(request(world).brief_pr)
    world.run()
    assert request(world).state == st.R_ACCEPTANCE, request(world).note
    return request(world).acceptance_pr


def ask(world: World, text: str, answer=None, number: int = 7, **scripts) -> st.Decision:
    """The owner writes `text`; the planner answers. Returns the newest decision."""
    world.agents.tasks["plan"] = [answer] if isinstance(answer, dict) else list(answer or [])
    world.agents.tasks.update(scripts)
    world.hub.say(number, text)
    world.run()
    return world.store.decisions()[-1]


def prompt(world: World) -> str:
    return world.agents.calls("plan")[-1]["prompt"]


# -- after everything has merged ---------------------------------------------------------


def test_a_row_that_changes_is_built_again_and_its_old_check_goes(world):
    accept = to_acceptance(world)
    change = ask(world, "Loud, please.", SHOUT, acceptance=[write({C1_PATH: C1_LOUD})])
    assert change.state == st.D_OPEN and change.component == "-"
    assert world.hub.pulls[change.pr] == (f"work/{SLUG}/decision-1", f"feat/{SLUG}")
    assert "Working out what this changes. The build waits for it." in world.hub.said(7)
    assert f"Approve #{change.pr} to make this change." in world.hub.said(7)
    body = world.hub.bodies[change.pr]
    assert "> Loud, please." in body and "- Built again, after having merged: `cube`" in body
    assert "| C1 | cube 3 is 27 (threshold: exact) | cube 3 prints 27! (threshold: exact) |" in body
    # The planner saw the plan and what had merged; the check's author, why it is rewritten.
    assert "Merged so far: `cube`." in prompt(world) and "Loud, please." in prompt(world)
    author = world.agents.calls("acceptance")[1]["prompt"]
    assert "It was right for the row as it was: cube 3 is 27" in author
    assert "the owner now wants something different: The cube is printed with a !" in author
    # The pull request takes the promoted check away and changes nothing else that is built.
    branch = f"work/{SLUG}/decision-1"
    assert world.read(branch, C1_PATH) is None and world.read(branch, "src/calc/cube.sh") == CUBE
    assert world.read(f"feat/{SLUG}", C1_PATH) == C1 and len(world.agents.build_calls) == 1

    world.agents.builds = [write({"src/calc/cube.sh": LOUD})]
    world.approve(change.pr)
    world.run()
    built = world.agents.build_calls[1]["prompt"]
    assert "## What changed\n\nThe owner changed the brief: The cube is printed with a !" in built
    assert "Print a !" in built and "had merged and is built again" in built
    assert "decision-needed" not in [label for _n, label in world.hub.labels]
    assert request(world).state == st.R_ACCEPTANCE and request(world).acceptance_pr == accept
    report = world.hub.bodies[accept]
    assert "Every condition for acceptance holds." in report and "### D1: The cube is" in report
    assert "The owner wrote:" in report and "| cube | #101, #104 | C1 |" in report
    world.approve(accept)
    world.run()
    assert request(world).state == st.R_DONE and world.read("trunk", C1_PATH) == C1_LOUD
    assert world.read("trunk", "src/calc/cube.sh") == LOUD
    assert touches(world) == ["gate1", "change", "change", "gate2"]


def test_a_new_row_keeps_what_the_gate_saw_of_the_others(world):
    world.agents.builds = [BROKEN, GOOD]
    accept = to_acceptance(world)
    change = ask(world, "2 as well.", ADD, number=accept, acceptance=[write({C2_PATH: C2})])
    assert "| C2 | - | cube 2 is 8 (threshold: exact) |" in world.hub.bodies[change.pr]
    assert world.read(f"work/{SLUG}/decision-1", C1_PATH) == C1  # its row stands
    assert len(world.agents.calls("acceptance")) == 2  # and its check is not written again
    world.approve(change.pr)
    world.run()
    world.approve(accept)
    world.run()
    assert request(world).state == st.R_DONE, request(world).note
    assert (world.read("trunk", C1_PATH), world.read("trunk", C2_PATH)) == (C1, C2)


def test_a_question_is_answered_on_the_request_and_nothing_is_built(world):
    accept = to_acceptance(world)
    calls = world.gate_calls
    change = ask(world, "Does it do 0?", {"outcome": "reply", "reply": "Yes: cube 0 is 0."})
    assert change.state == st.D_DISMISSED and "Yes: cube 0 is 0." in world.hub.said(7)
    assert request(world).state == st.R_ACCEPTANCE and world.gate_calls == calls
    # What was said is not lost when they come back to it.
    ask(world, "And 1?", {"outcome": "reply", "reply": "Yes."})
    assert "> Does it do 0?\n\nYou replied: Yes: cube 0 is 0." in prompt(world)
    world.approve(accept)
    world.run()
    assert request(world).state == st.R_DONE and len(world.agents.build_calls) == 1


def test_the_owners_last_word_on_the_finished_work_counts(world):
    accept = to_acceptance(world)
    world.hub.say(accept, "Hm.")
    world.approve(accept)
    world.run()
    assert request(world).state == st.R_DONE and not world.store.decisions()


def test_a_remark_after_the_approval_holds_the_landing(world):
    accept = to_acceptance(world)
    world.approve(accept)
    ask(world, "Wait. Loud, please.", SHOUT, acceptance=[write({C1_PATH: C1_LOUD})])
    assert world.read("trunk", "src/calc/cube.sh") is None
    assert request(world).state == st.R_ACCEPTANCE


# -- while it is being built -------------------------------------------------------------


def while_building(world: World, text: str, script):
    """A build during which the owner writes on the request."""
    def build(worktree):
        world.hub.say(7, text)
        return script(worktree) if callable(script) else script
    return build


def test_a_comment_during_a_build_holds_it_and_changes_what_is_built(world):
    world.agents.tasks = {"plan": [BOTH, SHOUT],
                          "acceptance": [write({C1_PATH: C1, ROW_D1["final"]: D1}),
                                         write({C1_PATH: C1_LOUD})]}
    world.agents.builds = [while_building(world, "Loud. And no doubling.", GOOD),
                           write({"src/calc/cube.sh": LOUD})]
    world.daemon.concurrency = 1
    world.run()
    world.approve(request(world).brief_pr)
    world.run()
    [change] = world.store.decisions()
    assert "- No longer built: `double`" in world.hub.bodies[change.pr]
    assert len(world.agents.build_calls) == 1  # `double` was not started
    assert world.state("cube", SLUG).state == st.GATE
    assert "No component has merged yet." in prompt(world)
    world.approve(change.pr)
    world.run()
    again = world.agents.build_calls[1]["prompt"]
    assert "What was written for this component so far is in the working directory." in again
    assert request(world).state == st.R_ACCEPTANCE
    assert [c.component for c in world.store.components("fix", SLUG)] == ["cube"]


def test_a_component_can_be_added_and_the_others_go_on_as_they_were(world):
    world.agents.builds = [while_building(world, "Double too.", GOOD),
                           write({"src/calc/dbl.sh": "dbl() { echo $(( $1 * 2 )); }\n"})]
    world.agents.tasks = {"plan": [PLAN, {**BOTH, "outcome": "change", "what": "Doubles too"}],
                          "acceptance": [write({C1_PATH: C1}), write({ROW_D1["final"]: D1})]}
    world.run()
    world.approve(request(world).brief_pr)
    world.run()
    [change] = world.store.decisions()
    assert change.proposal["components"] == {} and "- New: `double`" in world.hub.bodies[change.pr]
    world.approve(change.pr)
    world.run()
    assert request(world).state == st.R_ACCEPTANCE and len(world.agents.build_calls) == 2


def test_an_edit_of_the_request_is_heard_and_reaches_the_builder(world):
    to_acceptance(world)
    world.agents.tasks["plan"] = [SHOUT]
    world.agents.tasks["acceptance"] = [write({C1_PATH: C1_LOUD})]
    world.hub.issues[7]["body"] = FORM.format(kind="feature").replace("Volumes.", "For a stadium.")
    world.run()
    [change] = world.store.decisions()
    assert "For a stadium." in prompt(world) and "The owner edited the request." in prompt(world)
    assert "> (an edit of the request)" in world.hub.bodies[change.pr]
    world.agents.builds = [write({"src/calc/cube.sh": LOUD})]
    world.approve(change.pr)
    world.run()
    assert "For a stadium." in world.agents.build_calls[1]["prompt"]


# -- a change that is not taken as it is -------------------------------------------------


def test_a_reply_to_the_change_has_it_worked_out_again(world):
    to_acceptance(world)
    change = ask(world, "Loud, please.", SHOUT, acceptance=[write({C1_PATH: C1_LOUD})])
    world.approve(change.pr)
    twice = C1_LOUD.replace("27!", "27!!")
    again = ask(world, "Two of them.", {**SHOUT, "what": "Two !", "rows": [
        {**ROW_C1, "statement": "cube 3 prints 27!!"}]}, number=change.pr,
        acceptance=[write({C1_PATH: twice})])
    assert again.id == change.id and again.pr == change.pr and again.state == st.D_OPEN
    assert "Loud, please.\n\nTwo of them." in prompt(world)
    assert "You proposed the plan below" in prompt(world) and "cube 3 prints 27!" in prompt(world)
    assert world.hub.titles[change.pr] == "Change D1: Two !"
    assert world.read(f"work/{SLUG}/decision-1",
                      f"specs/{SLUG}/acceptance/test_c1.sh.staged") == twice


def test_closing_the_change_leaves_the_brief_as_it_was(world):
    accept = to_acceptance(world)
    change = ask(world, "Loud, please.", SHOUT, acceptance=[write({C1_PATH: C1_LOUD})])
    world.hub.closed.add(change.pr)
    world.run()
    assert "The brief stays as it was." in world.hub.said(7) and not world.hub.labels
    world.approve(accept)
    world.run()
    assert request(world).state == st.R_DONE and world.read("trunk", C1_PATH) == C1


def test_a_change_that_cannot_be_worked_out_does_not_stop_the_build(world):
    accept = to_acceptance(world)
    change = ask(world, "Make it nice.")  # no answer is scripted, so the runs fail
    assert change.state == st.D_REPLACED and change.failures == 3
    assert "The factory could not make this change, and goes on" in world.hub.said(7)
    world.approve(accept)
    world.run()
    assert request(world).state == st.R_DONE


@pytest.mark.parametrize("answer, problem", [
    ({**ADD, "rows": [ROW_C1]}, "This is the plan as it was approved."),
    ({**ADD, "rows": [ROW_C1], "summary": "Other."}, "Nothing would be built"),
    ({**ADD, "rows": [ROW_D1], "components": [DOUBLE]}, "Component `cube` has merged, so"),
    ({**BOTH, "outcome": "change", "what": "x", "rows": [
        {**ROW_C1, "component": "double"}, {**ROW_D1, "component": "cube"}]},
     "Row `C1` did not change and `cube` has already met it"),
    ({**SHOUT, "rebuild": ["cube"]}, "`rebuild` names `cube`."),
    ({**SHOUT, "what": ""}, "`what` is empty."),
    ({"outcome": "decision", "decision": 4}, "`decision` must be the number"),
    ({"outcome": "reply"}, "`reply` is empty.")])
def test_a_change_the_factory_cannot_make_goes_back_to_the_planner(world, answer, problem):
    to_acceptance(world)
    change = ask(world, "Loud, please.", [answer, SHOUT], acceptance=[write({C1_PATH: C1_LOUD})])
    assert problem in prompt(world) and change.state == st.D_OPEN


def test_a_change_may_list_the_checks_the_factory_replaces(world):
    to_acceptance(world)
    listed = {**SHOUT, "blast_radius": {"changed_tests": [C1_PATH, "tests/unit/test_square.sh"]}}
    change = ask(world, "Loud, please.", listed, acceptance=[write({C1_PATH: C1_LOUD})])
    assert change.state == st.D_OPEN and len(world.agents.calls("plan")) == 2
    plan = world.read(f"work/{SLUG}/decision-1", f"specs/{SLUG}/plan.yaml")
    assert "tests/unit/test_square.sh" in plan.split("blast_radius")[1]
    assert C1_PATH not in plan.split("blast_radius")[1]


def test_the_finished_work_is_judged_once_on_the_commit_it_is_on(world, monkeypatch):
    monkeypatch.setattr(Workshop, "is_local", False)  # as on GitHub, where fetches are spaced
    world.daemon.fetch_interval = 3600.0
    log: list[str] = []
    world.daemon._log = log.append
    to_acceptance(world)
    world.daemon.refresh(force=True)
    world.agents.builds = [write({"src/calc/cube.sh": LOUD})]
    change = ask(world, "Loud, please.", SHOUT, acceptance=[write({C1_PATH: C1_LOUD})])
    world.approve(change.pr)
    world.run()
    world.daemon.refresh(force=True)
    world.run()
    judged = [line for line in log if "Gate 2: every check passed" in line]
    tip = world.fx.repo.commit(f"refs/heads/feat/{SLUG}")
    assert len(judged) == 2 and tip[:10] in judged[1]


# -- beside a decision, and when work has stopped ----------------------------------------


def stopped_world(world: World) -> st.Decision:
    world.agents.tasks["acceptance"] = [write({C1_PATH: C1_WRONG}), write({C1_PATH: C1})]
    world.agents.builds = [OBJECTION, GOOD]
    world.agents.tasks["decide"] = [AMEND]
    world.run()
    world.approve(request(world).brief_pr)
    world.run()
    return world.store.decisions()[0]


def test_an_answer_to_a_decision_given_on_the_request_reaches_it(world):
    first = stopped_world(world)
    assert first.state == st.D_OPEN
    stop = {"summary": "Stop", "explanation": "They said so.", "options": OPTIONS,
            "recommendation": 1, "action": "stop"}
    ask(world, "2, please.", {"outcome": "decision", "decision": 1}, decide=[stop])
    assert "D1, component `cube`: C1 expects 28; 3 cubed is 27" in prompt(world)
    assert "2, please." in world.agents.calls("decide")[1]["prompt"]
    decision, change = world.store.decisions()
    assert decision.pr == first.pr and world.hub.titles[first.pr] == "Decision D1: Stop"
    assert change.state == st.D_DISMISSED and "Taken as your answer to decision D1." \
        in world.hub.said(7)


def test_a_change_settles_a_decision_about_what_it_changes(world):
    first = stopped_world(world)
    change = ask(world, "Loud, please.", SHOUT, acceptance=[write({C1_PATH: C1_LOUD})])
    world.agents.builds = [write({"src/calc/cube.sh": LOUD})]
    world.approve(change.pr)
    world.run()
    assert [d.state for d in world.store.decisions()] == [st.D_REPLACED, st.D_MERGED]
    assert first.pr in world.hub.closed and request(world).state == st.R_ACCEPTANCE


def test_a_decision_about_something_else_is_made_again_on_the_changed_brief(world):
    first = stopped_world(world)
    change = ask(world, "Double too.", {**BOTH, "outcome": "change", "what": "Doubles too"},
                 acceptance=[write({ROW_D1["final"]: D1}), write({C1_PATH: C1})], decide=[AMEND])
    world.agents.builds = [write({"src/calc/dbl.sh": "dbl() { echo $(( $1 * 2 )); }\n"}), GOOD]
    world.approve(change.pr)
    world.run()
    decision = world.store.decisions()[0]
    assert decision.state == st.D_OPEN and decision.pr == first.pr
    plan = world.read(f"work/{SLUG}/decision-1", f"specs/{SLUG}/plan.yaml")
    assert "name: double" in plan  # the change is not undone by the older decision


def test_retry_puts_a_component_the_factory_gave_up_on_back_in_the_queue(world):
    world.agents.builds = [OBJECTION, GOOD]
    world.run()
    world.approve(request(world).brief_pr)
    world.run()  # no decision is scripted, so the planner's runs fail
    assert world.store.decisions()[0].state == st.D_MANUAL
    ask(world, "retry")
    assert request(world).state == st.R_ACCEPTANCE and "Started again." in world.hub.said(7)
    ask(world, "Retry.")
    assert "Nothing is stopped." in world.hub.said(7) and len(world.store.decisions()) == 1


def test_closing_the_request_stops_it_and_withdraws_what_is_open(world):
    accept = to_acceptance(world)
    change = ask(world, "Loud, please.", SHOUT, acceptance=[write({C1_PATH: C1_LOUD})])
    world.hub.issues[7]["state"] = "closed"
    world.run()
    assert request(world).state == st.R_STOPPED and {accept, change.pr} <= world.hub.closed
    world.hub.issues[7]["state"] = "open"
    ask(world, "retry")
    assert request(world).state == st.R_ACCEPTANCE and request(world).acceptance_pr != accept
    assert "The change was not taken." in world.hub.said(7)


# -- components without rows, and those that change hands --------------------------------


def test_a_merged_component_without_rows_is_built_again_when_it_is_named(fx, tmp_path):
    world = World(fx, tmp_path, feature=False)
    world.hub.file(7, "Add cube", FORM.format(kind="refactor"))
    plan = {**PLAN, "rows": [], "max_changed_lines": 50}
    world.agents.tasks = {"plan": [plan]}
    world.agents.builds = [GOOD, write({"src/calc/cube.sh": LOUD})]
    to_acceptance(world)
    moved = {**plan, "outcome": "change", "what": "Print a !", "summary": "Moves it, loudly."}
    change = ask(world, "Loud, please.", [moved, {**moved, "rebuild": ["cube"]}])
    assert "`cube` merged and owns no row. Name it in `rebuild`" in prompt(world)
    assert "Nothing would be built" in prompt(world) and change.state == st.D_OPEN
    world.approve(change.pr)
    world.run()
    world.approve(request(world).acceptance_pr)
    world.run()
    assert request(world).state == st.R_DONE and world.read("trunk", "src/calc/cube.sh") == LOUD


def test_a_component_that_gets_another_builder_gets_its_check_from_another_vendor(world):
    dbl = write({"src/calc/dbl.sh": "dbl() { echo $(( $1 * 2 )); }\n"})
    world.agents.tasks = {"plan": [PLAN, {**BOTH, "outcome": "change", "what": "Doubles too",
                                          "components": [*PLAN["components"],
                                                         {**DOUBLE, "class": "core"}]}],
                          "acceptance": [write({C1_PATH: C1})],
                          "acceptance.agy": [write({C1_PATH: C1, ROW_D1["final"]: D1})]}
    world.agents.builds = [while_building(world, "Double too, with care.", GOOD), GOOD, dbl]
    world.daemon.concurrency = 1
    world.run()
    world.approve(request(world).brief_pr)
    world.run()
    [change] = world.store.decisions()
    assert change.proposal["components"] == {"cube": "restart"}
    world.approve(change.pr)
    world.run()
    assert request(world).state == st.R_ACCEPTANCE, request(world).note
    assert [call["harness"] for call in world.agents.build_calls] == ["claude", "agy", "agy"]
