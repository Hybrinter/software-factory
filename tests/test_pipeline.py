"""The full loop: a request becomes a brief, components, decisions and an accepted
feature. GitHub and the agents are stand-ins; the gate's rules are the real ones."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from conftest import CUBE
from factory import store as st
from factory.agents import AgentResult
from fakes import World, write

FORM = "### What\n\nAdd a cube function.\n\n### Why\n\nVolumes.\n\n### Constraints\n\n" \
       "_No response_\n\n### Kind\n\n{kind}\n"
SLUG = "add-cube-7"
C1_PATH = "tests/acceptance/test_c1.sh"
C1 = """\
# C1
. src/calc/cube.sh
got=$(cube 3)
[ -n "$FACTORY_EVIDENCE" ] && echo "{\\"row\\": \\"C1\\", \
\\"file\\": \\"tests/acceptance/test_c1.sh\\", \\"name\\": \\"cube 3\\", \
\\"value\\": $got, \\"limit\\": 27, \\"relation\\": \\"==\\"}" >> "$FACTORY_EVIDENCE"
[ "$got" = 27 ]
"""
C1_WRONG = '# C1\n. src/calc/cube.sh\n[ "$(cube 3)" = 28 ]\n'  # no cube can pass this
C1_WEAK = "# C1\n[ 1 = 1 ]\n"  # passes before the feature exists
C2 = '# C2\n. src/calc/cube.sh\n[ "$(cube 2)" = 8 ]\n'
ROW_C1 = {"id": "C1", "statement": "cube 3 is 27", "kind": "exact", "threshold": "exact",
          "source": "the request", "component": "cube", "check": "tests", "final": C1_PATH}
ROW_C2 = {**ROW_C1, "id": "C2", "statement": "cube 2 is 8",
          "final": "tests/acceptance/test_c2.sh"}
PLAN = {
    "outcome": "plan", "title": "Cube", "summary": "Adds a cube function.",
    "interfaces": "`cube n` in `src/calc/cube.sh` prints n cubed.",
    "rows": [ROW_C1],
    "components": [{"name": "cube", "purpose": "The cube function",
                    "paths": ["src/calc/cube.sh"]}],
    "blast_radius": {}, "questions": [], "assumptions": ["Integers only."],
}
GOOD = write({"src/calc/cube.sh": CUBE})
OBJECTION = AgentResult(
    "claude", "sonnet", ok=True, outcome="check_wrong", summary="C1 is wrong.",
    detail={"outcome": "check_wrong", "row": "C1", "reason": "3 cubed is 27; the check wants 28."})
OPTIONS = [{"label": "Correct the check", "effect": "C1 compares with 27."},
           {"label": "Stop", "effect": "Nothing is built."}]
AMEND = {"summary": "C1 expects 28; 3 cubed is 27", "explanation": "The check has a typo.",
         "options": OPTIONS, "recommendation": 0, "action": "amend_check", "row": "C1",
         "instruction": "Compare with 27."}


@pytest.fixture
def world(fx, tmp_path) -> World:
    world = World(fx, tmp_path, feature=False)
    world.hub.file(7, "Add cube", FORM.format(kind="feature"))
    world.agents.tasks = {"plan": [PLAN], "acceptance": [write({C1_PATH: C1})]}
    return world


def request(world: World) -> st.RequestState:
    return world.store.request("fix", 7)


def touches(world: World, slug: str = SLUG) -> list[str]:
    return [touch["kind"] for touch in world.store.touches("fix", slug)]


def to_brief(world: World) -> int:
    world.run()
    assert request(world).state == st.R_BRIEF, request(world).note
    return request(world).brief_pr


def to_acceptance(world: World) -> int:
    world.approve(to_brief(world))
    world.run()
    assert request(world).state == st.R_ACCEPTANCE, request(world).note
    return request(world).acceptance_pr


# -- the whole loop ----------------------------------------------------------------------


def test_a_feature_goes_from_request_to_trunk_on_two_owner_touches(world):
    world.agents.builds = [GOOD]
    brief = to_brief(world)
    body = world.hub.bodies[brief]
    # The brief is the plan rendered, with what a second reader says the check asserts.
    assert "| C1 | cube 3 is 27 | exact | exact (the request) | what C1's code asserts |" in body
    assert "Gate 1" in body and "Integers only." in body
    # The owner sees a card, and under it the brief as the gate enforces it.
    card, whole = body.split("<details>")
    assert "- C1: cube 3 is 27\n" in card and "- Integers only.\n" in card
    assert world.read(f"work/{SLUG}/brief", f"specs/{SLUG}/brief.md") in whole
    assert world.read(f"work/{SLUG}/brief", f"specs/{SLUG}/acceptance/test_c1.sh.staged") == C1
    assert world.hub.pulls[brief] == (f"work/{SLUG}/brief", f"feat/{SLUG}")
    assert not world.agents.build_calls  # nothing is built before the owner approves
    assert world.read(f"feat/{SLUG}", f"specs/{SLUG}/plan.yaml") is None

    world.approve(brief)
    world.run()
    assert world.state("cube", SLUG).state == st.MERGED
    acceptance = request(world).acceptance_pr
    assert world.hub.pulls[acceptance] == (f"feat/{SLUG}", "trunk")
    report = world.hub.bodies[acceptance]
    assert "# Evidence report: Cube" in report and "Every condition for acceptance holds." in report
    assert "passes: cube 3 27 (must be == 27) | red | `tests` (test)" in report
    assert "None. The acceptance rows and their checks are as approved at Gate 1." in report
    assert "- [ ] fine <!-- factory:sample pr=101 -->" in report
    assert world.read("trunk", "src/calc/cube.sh") is None  # not landed without the owner
    calls = world.gate_calls
    world.run()
    assert world.gate_calls == calls  # the gate is not run again until something changes
    assert request(world).state == st.R_ACCEPTANCE

    world.approve(acceptance)
    world.run()
    assert request(world).state == st.R_DONE
    assert world.read("trunk", "src/calc/cube.sh") == CUBE
    assert world.read("trunk", C1_PATH) == C1
    assert touches(world) == ["gate1", "gate2"]
    assert world.hub.issues[7]["state"] == "closed"
    assert "2 action(s) from you: gate1, gate2" in world.hub.said(7)
    # The planner read the request; the author never saw the builders' vendor; the
    # translator saw the code and not the row.
    assert "Add a cube function." in world.agents.calls("plan")[0]["prompt"]
    assert world.agents.calls("acceptance")[0]["model"] == "gemini-4-neon-high"
    translated = world.agents.calls("translate")[0]["prompt"]
    assert "cube 3" in translated and "cube 3 is 27" not in translated
    assert "cube 3 is 27" in world.agents.calls("compare")[0]["prompt"]


def test_the_report_leaves_out_what_an_earlier_features_check_measured(world):
    """Every promoted check runs again for each feature, and row IDs start from the same
    letter and number each time."""
    old = C1.replace(". src/calc/cube.sh\n", "").replace("$(cube 3)", "27").replace(
        "test_c1.sh", "test_old.sh").replace("cube 3", "an older feature")
    world.fx.commit("trunk", "trunk", {"tests/acceptance/test_old.sh": old}, "an old feature")
    world.fx._git("checkout", "-q", "--detach")
    world.agents.builds = [GOOD]
    report = world.hub.bodies[to_acceptance(world)]
    assert "passes: cube 3 27 (must be == 27) | red |" in report
    assert "an older feature" not in report


class Later(Exception):
    """The clock reached the end of the test."""


def rests(world: World, monkeypatch, seconds: int) -> None:
    """Run the daemon as the service does, for this long on a clock only its rests move."""
    clock = [time.monotonic()]
    end = clock[0] + seconds
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])

    def rest(for_seconds):
        clock[0] += for_seconds
        if clock[0] > end:
            raise Later

    monkeypatch.setattr(world.daemon.live, "rest", rest)
    world.daemon.poll_seconds = 15
    with pytest.raises(Later):
        world.daemon.run()


def test_the_owner_hears_that_a_request_was_taken_on(world):
    to_brief(world)
    first = next(body for number, body in world.hub.comments if number == 7)
    assert first.startswith("Planning this.") and world.hub.said(7).count("Planning this.") == 1


def test_a_waiting_brief_is_looked_at_every_fifteen_seconds(world, monkeypatch):
    brief = to_brief(world)
    looks, pull, gates = [], world.hub.pull, world.gate_calls
    world.hub.pull = lambda number: looks.append(number) or pull(number)
    rests(world, monkeypatch, 120)
    assert set(looks) == {brief} and 8 <= len(looks) <= 9 and world.gate_calls == gates


def test_a_gate_that_cannot_decide_is_not_asked_as_often_as_github(world, monkeypatch):
    """A look costs nothing and a gate run does: only the look is made more often."""
    brief = to_brief(world)
    world.approve(brief)
    runs = []
    world.daemon._judge = lambda target, number: runs.append(number) or {"state": "error"}
    rests(world, monkeypatch, 240)
    assert set(runs) == {brief} and 4 <= len(runs) <= 5


def test_only_an_owners_issue_is_a_request(world):
    world.hub.issues.clear()
    world.hub.file(8, "Add cube", FORM.format(kind="feature"), author="stranger")
    world.hub.file(9, "No label", FORM.format(kind="feature"), labels=())
    world.run()
    assert world.store.requests() == [] and not world.hub.comments
    assert not world.agents.task_calls


DRAFT = ("factory-request", "draft")


@pytest.mark.parametrize("author", ["agents", "owner"])
def test_a_draft_starts_when_an_owner_takes_the_label_off(world, author):
    world.hub.issues.clear()
    world.hub.file(7, "Add cube", FORM.format(kind="feature"), author=author, labels=DRAFT)
    world.run()
    assert world.store.requests() == [] and not world.agents.task_calls
    world.hub.undraft(7, "Owner")
    world.run()
    assert request(world).state == st.R_BRIEF


@pytest.mark.parametrize("login", ["agents", ""])
def test_nobody_but_an_owner_can_start_a_draft(world, login):
    world.hub.issues.clear()
    world.hub.file(7, "Add cube", FORM.format(kind="feature"), author="agents", labels=DRAFT)
    world.hub.undraft(7, login)
    world.run()
    assert world.store.requests() == [] and not world.agents.task_calls


def test_a_stopped_request_that_began_as_a_draft_can_be_started_again(world):
    world.hub.issues.clear()
    world.hub.file(7, "Add cube", FORM.format(kind="feature"), author="agents", labels=DRAFT)
    world.hub.undraft(7)
    world.agents.tasks["plan"].insert(0, {"outcome": "decline", "reason": "Too vague."})
    world.run()
    assert request(world).state == st.R_STOPPED
    world.hub.say(7, "Make it cube whole numbers.")
    world.run()
    assert request(world).state == st.R_BRIEF


def test_a_kind_the_factory_does_not_know_is_answered(world):
    world.hub.issues.clear()
    world.hub.file(8, "Study the cube", FORM.format(kind="survey"))
    world.run()
    assert world.store.request("fix", 8).state == st.R_STOPPED
    assert "is not a kind of request" in world.hub.said(8) and not world.agents.task_calls


def test_a_refactor_has_no_new_check_and_lands_on_the_existing_ones(world):
    world.hub.issues.clear()
    world.hub.file(7, "Drop util", FORM.format(kind="refactor"))
    world.agents.tasks["plan"] = [{
        "outcome": "plan", "title": "Drop util", "summary": "Removes the unused helpers.",
        "rows": [], "components": [{"name": "tidy", "purpose": "Remove util.sh",
                                    "paths": ["src/calc/util.sh"]}],
        "blast_radius": {"deleted": ["src/calc/util.sh"]}, "max_changed_lines": 20}]
    world.agents.builds = [lambda worktree: (worktree / "src/calc/util.sh").unlink()]
    world.run()
    brief = request(world).brief_pr
    assert "A refactor changes no behaviour" in world.hub.bodies[brief]
    assert "at most 20 lines" in world.hub.bodies[brief]
    assert not world.agents.calls("acceptance")
    world.approve(brief)
    world.run()
    assert "no acceptance check of its own" in world.agents.build_calls[0]["prompt"]
    report = world.hub.bodies[request(world).acceptance_pr]
    assert "A refactor has no new check to pass." in report
    assert "- Deleted: `src/calc/util.sh`" in report
    world.approve(request(world).acceptance_pr)
    world.run()
    assert request(world).state == st.R_DONE
    assert world.read("trunk", "src/calc/util.sh") is None
    assert touches(world, "drop-util-7") == ["gate1", "gate2"]


# -- before Gate 1 -----------------------------------------------------------------------


def test_a_check_that_passes_before_the_feature_goes_back_to_its_author(world):
    seen = {}

    def second(worktree):
        seen["in place"] = (worktree / C1_PATH).read_text()
        write({C1_PATH: C1})(worktree)

    world.agents.tasks["acceptance"] = [write({C1_PATH: C1_WEAK}), second]
    to_brief(world)
    again = world.agents.calls("acceptance")[1]["prompt"]
    assert "still passes" in again and "Rewrite it" in again
    assert seen["in place"] == C1_WEAK  # the author sees the file that was refused
    assert len(world.agents.calls("translate")) == 1  # the weak check was never translated


def test_when_no_check_fails_first_the_planner_hears_and_then_the_owner(world):
    world.agents.tasks["acceptance"] = [write({C1_PATH: C1_WEAK + f"# {n}\n"}) for n in range(3)]
    world.run()
    # The row or the path it named may be at fault, so the planner is asked again.
    again = world.agents.calls("plan")[1]["prompt"]
    assert "fails before the feature exists" in again and "is not collected" in again
    assert request(world).state == st.R_STOPPED  # nothing more was scripted for it
    assert "could not get past this" in world.hub.said(7)
    assert (7, "decision-needed") in world.hub.labels and not world.hub.pulls


def test_a_check_that_misreads_its_row_is_exposed_by_the_back_translation(world):
    misread = '# C1\n. src/calc/cube.sh\n[ "$(cube 1)" = 1 ]\n'  # true of squares too
    world.agents.tasks["acceptance"] = [write({C1_PATH: misread}), write({C1_PATH: C1})]
    world.agents.tasks["translate"] = [
        {"rows": [{"row": "C1", "asserts": "cube 1 prints 1"}]},
        {"rows": [{"row": "C1", "asserts": "cube 3 prints 27"}]}]
    world.agents.tasks["compare"] = [
        {"rows": [{"row": "C1", "same": False, "difference": "It tries 1, where the row says 3."}]}]
    brief = to_brief(world)
    again = world.agents.calls("acceptance")[1]["prompt"]
    assert "It tries 1, where the row says 3." in again and "cube 1 prints 1" in again
    assert "cube 3 prints 27" in world.hub.bodies[brief]
    assert "Known gaps" not in world.hub.bodies[brief]
    assert world.read(f"work/{SLUG}/brief", f"specs/{SLUG}/acceptance/test_c1.sh.staged") == C1


def test_a_mismatch_the_author_cannot_close_is_stated_in_the_brief(world):
    world.agents.tasks["acceptance"] = [write({C1_PATH: C1 + f"# {n}\n"}) for n in range(3)]
    world.agents.tasks["compare"] = [
        {"rows": [{"row": "C1", "same": False, "difference": "Only one input is tried."}]}] * 3
    brief = to_brief(world)
    body = world.hub.bodies[brief]
    assert "**Known gaps.**" in body and "- C1: " in body and "Only one input is tried." in body
    assert len(world.agents.calls("acceptance")) == 3  # the first, and two more rounds


def test_the_owners_comment_on_the_brief_revises_it_and_keeps_unchanged_checks(world):
    world.agents.tasks["plan"].append({**PLAN, "rows": [ROW_C1, ROW_C2]})
    world.agents.tasks["acceptance"].append(write({"tests/acceptance/test_c2.sh": C2}))
    world.agents.builds = [GOOD]
    brief = to_brief(world)
    world.hub.say(brief, "Also check that cube 2 is 8.")
    world.run()
    assert request(world).brief_pr == brief and request(world).revisions == 1
    assert "Also check that cube 2 is 8." in world.agents.calls("plan")[1]["prompt"]
    rewrite = world.agents.calls("acceptance")[1]["prompt"]
    assert "### Row C2" in rewrite and "### Row C1" not in rewrite  # C1's check is kept
    assert "| C2 | cube 2 is 8 |" in world.hub.bodies[brief]
    assert touches(world) == ["revision"]
    world.run()
    assert len(world.agents.calls("plan")) == 2  # the same comment is not acted on twice
    world.approve(brief)
    world.run()
    assert request(world).state == st.R_ACCEPTANCE
    assert world.read(f"feat/{SLUG}", "tests/acceptance/test_c2.sh") == C2


def test_a_plan_the_gate_would_refuse_goes_back_to_the_planner_with_the_reasons(world):
    bad = {**PLAN, "rows": [{**ROW_C1, "final": "src/calc/test_c1.sh", "check": "lint"}]}
    world.agents.tasks["plan"].insert(0, bad)
    to_brief(world)
    again = world.agents.calls("plan")[1]["prompt"]
    assert "is not under the repository's test paths" in again
    assert "static check, which cannot judge a row" in again
    assert '"final": "src/calc/test_c1.sh"' in again  # it is shown what it answered


def test_a_planner_that_keeps_failing_stops_the_request_and_tells_the_owner(world):
    world.agents.tasks["plan"] = []
    world.run()
    assert request(world).state == st.R_STOPPED and request(world).failures == 3
    assert "could not get past this after 3 tries" in world.hub.said(7)


def test_a_usage_limit_while_planning_parks_the_queue_and_costs_nothing(world):
    reset = time.time() + 3600
    world.agents.tasks["plan"].insert(0, AgentResult(
        "claude", "claude-opus-5-6", failure="usage_limit", resets_at=reset, summary="limit"))
    world.run()
    assert request(world).state == st.R_NEW and request(world).failures == 0
    assert world.store.parked("claude")[0] == reset and len(world.agents.calls("plan")) == 1
    world.store.park("claude", time.time() - 1, "the window reset")
    to_brief(world)


def test_a_credential_in_a_check_never_reaches_github(world):
    from fakes import TOKEN
    world.agents.tasks["acceptance"] = [write({C1_PATH: C1 + f"# {TOKEN}\n"})]
    world.run()
    assert request(world).state == st.R_STOPPED and not world.hub.pulls
    assert not world.remote_has(f"work/{SLUG}/brief")
    assert all(TOKEN not in body for _n, body in world.hub.comments)


# -- decisions ---------------------------------------------------------------------------


def wrong_check_world(world: World) -> int:
    """The approved check is wrong and the builder says so. Returns the brief's number."""
    world.agents.tasks["acceptance"] = [write({C1_PATH: C1_WRONG}), write({C1_PATH: C1})]
    world.agents.builds = [OBJECTION, GOOD]
    brief = to_brief(world)
    world.approve(brief)
    return brief


def test_a_wrong_check_reaches_the_owner_as_a_decision_and_is_amended(world):
    wrong_check_world(world)
    world.agents.tasks["decide"] = [AMEND]
    world.run()
    [decision] = world.store.decisions()
    assert decision.state == st.D_OPEN and decision.cause == "check_wrong"
    number = decision.pr
    assert world.hub.pulls[number] == (f"work/{SLUG}/decision-1", f"feat/{SLUG}")
    assert world.hub.titles[number] == "Decision D1: C1 expects 28; 3 cubed is 27"
    body = world.hub.bodies[number]
    assert "| 1 (recommended) | Correct the check | C1 compares with 27. |" in body
    assert "Approve this pull request to take the recommended option." in body
    assert "3 cubed is 27; the check wants 28." in body  # what the builder reported
    assert f"Approve #{number}" in world.hub.said(7) and (7, "decision-needed") in world.hub.labels
    # The planner saw the builder's report; the author was told what to change.
    assert "the check wants 28" in world.agents.calls("decide")[0]["prompt"]
    assert "Compare with 27." in world.agents.calls("acceptance")[1]["prompt"]
    # The pull request holds the amended check, the plan and brief that follow from it,
    # and the record of the decision. Nothing has changed on the feature branch.
    branch = f"work/{SLUG}/decision-1"
    assert world.read(branch, f"specs/{SLUG}/acceptance/test_c1.sh.staged") == C1
    assert "### D1: C1 expects 28; 3 cubed is 27" in world.read(branch,
                                                                 f"specs/{SLUG}/decisions.md")
    assert world.read(f"feat/{SLUG}", f"specs/{SLUG}/acceptance/test_c1.sh.staged") == C1_WRONG
    assert world.state("cube", SLUG).state == st.DECISION and len(world.agents.build_calls) == 1

    world.approve(number)
    world.run()
    assert world.state("cube", SLUG).state == st.MERGED
    retry = world.agents.build_calls[1]["prompt"]
    assert "amended by the owner's decision D1" in retry and "Compare with 27." in retry
    report = world.hub.bodies[request(world).acceptance_pr]
    assert "### D1: C1 expects 28; 3 cubed is 27" in report
    assert "Row C1: its check was amended" in report
    world.approve(request(world).acceptance_pr)
    world.run()
    assert request(world).state == st.R_DONE and world.read("trunk", C1_PATH) == C1
    assert touches(world) == ["gate1", "decision", "gate2"]


def test_an_objection_the_planner_finds_wrong_goes_back_to_the_builder(world):
    world.agents.tasks["acceptance"] = [write({C1_PATH: C1})]
    world.agents.builds = [OBJECTION, GOOD]
    world.agents.tasks["decide"] = [{
        "summary": "C1 is right", "explanation": "3 cubed is 27, as the check says.",
        "options": OPTIONS, "recommendation": 0, "action": "dismiss", "row": "C1",
        "instruction": "Read the check again."}]
    world.approve(to_brief(world))
    world.run()
    assert world.state("cube", SLUG).state == st.MERGED
    assert [d.state for d in world.store.decisions()] == [st.D_DISMISSED]
    assert "The planner looked at the report and disagrees" in world.agents.build_calls[1]["prompt"]
    assert "decision-needed" not in world.hub.said(7) and touches(world) == ["gate1"]


def test_replying_to_a_decision_makes_the_planner_recommend_again(world):
    wrong_check_world(world)
    world.agents.tasks["decide"] = [AMEND, {
        "summary": "Stop: the cube is not wanted", "explanation": "The owner said so.",
        "options": OPTIONS, "recommendation": 1, "action": "stop"}]
    world.run()
    number = world.store.decisions()[0].pr
    world.approve(number)  # an approval of the first recommendation, then a change of mind
    world.hub.say(number, "No. Stop this instead.")
    world.run()
    [decision] = world.store.decisions()
    assert decision.pr == number and decision.proposal["action"] == "stop"
    assert "No. Stop this instead." in world.agents.calls("decide")[1]["prompt"]
    assert world.hub.titles[number] == "Decision D1: Stop: the cube is not wanted"
    # The pull request now only records the decision: the check is as approved.
    branch = f"work/{SLUG}/decision-1"
    assert world.read(branch, f"specs/{SLUG}/acceptance/test_c1.sh.staged") == C1_WRONG
    assert decision.state == st.D_OPEN  # the earlier approval was of another commit
    world.approve(number)
    world.run()
    assert request(world).state == st.R_STOPPED and "decision D1" in request(world).note
    assert touches(world) == ["gate1", "reply", "decision"]
    assert len(world.agents.build_calls) == 1


def test_a_recommendation_the_factory_cannot_enact_goes_back_to_the_planner(world):
    wrong_check_world(world)
    world.agents.tasks["decide"] = [{**AMEND, "row": "Z9"}, AMEND]
    world.run()
    again = world.agents.calls("decide")[1]["prompt"]
    assert "`row` must name one of the plan's rows (C1)" in again
    assert world.store.decisions()[0].state == st.D_OPEN


def test_when_no_recommendation_can_be_prepared_the_owner_is_told_plainly(world):
    wrong_check_world(world)
    world.run()  # no decision is scripted, so the planner's runs fail
    [decision] = world.store.decisions()
    assert decision.state == st.D_MANUAL and decision.failures == 3
    assert "could not prepare a recommendation" in world.hub.said(7)
    assert "the check wants 28" in world.hub.said(7)


def test_retries_running_out_becomes_a_decision_to_try_again_with_guidance(world):
    zero = write({"src/calc/cube.sh": "cube() { echo 0; }\n"})
    world.agents.builds = [zero, zero, zero, GOOD]
    world.agents.tasks["decide"] = [{
        "summary": "Three attempts printed 0", "explanation": "The builders never multiplied.",
        "options": [{"label": "Try again", "effect": "A builder gets the hint."}, OPTIONS[1]],
        "recommendation": 0, "action": "retry", "instruction": "Multiply the argument thrice."}]
    world.approve(to_brief(world))
    world.run()
    [decision] = world.store.decisions()
    assert decision.cause == "exhausted" and decision.state == st.D_OPEN
    body = world.hub.bodies[decision.pr]
    assert "Guidance for the builder: Multiply the argument thrice." in body
    world.approve(decision.pr)
    world.run()
    assert world.state("cube", SLUG).state == st.MERGED
    assert "Multiply the argument thrice." in world.agents.build_calls[3]["prompt"]
    # The attempts start again.
    assert world.agents.build_calls[3]["model"] == "claude-sonnet-5-6-medium"


def test_a_change_the_checks_do_not_cover_waits_for_the_owners_review(fx, tmp_path):
    world = World(fx, tmp_path)  # the hand-made brief, whose component may write src/io/
    world.agents.builds = [write({"src/calc/cube.sh": CUBE, "src/io/out.sh": "out() { :; }\n"})]
    world.run()
    [decision] = world.store.decisions()
    assert decision.state == st.D_REVIEW and world.state().state == st.DECISION
    assert "Approve this pull request to merge it as it is" in world.hub.said(100)
    world.run()
    assert world.state().state == st.DECISION
    world.approve(100)
    world.run()
    assert world.state().state == st.MERGED
    assert world.read("feat/cube", "src/io/out.sh") == "out() { :; }\n"
    assert world.store.decisions()[0].state == st.D_MERGED


def test_the_owner_can_send_a_change_in_review_back_to_the_builder(fx, tmp_path):
    world = World(fx, tmp_path)
    world.agents.builds = [write({"src/calc/cube.sh": CUBE, "src/io/out.sh": "out() { :; }\n"}),
                           lambda worktree: (worktree / "src/io/out.sh").unlink()]
    world.run()
    world.hub.say(100, "Leave src/io alone.")
    world.run()
    assert world.state().state == st.MERGED
    assert "Leave src/io alone." in world.agents.build_calls[1]["prompt"]
    assert world.read("feat/cube", "src/io/out.sh") is None


# -- landing -----------------------------------------------------------------------------


def test_a_trunk_that_moved_is_merged_in_before_acceptance(world):
    world.agents.builds = [GOOD]
    brief = to_brief(world)
    world.commit("trunk", {"docs/notes.md": "the trunk moved\n"})
    world.approve(brief)
    world.run()
    current = request(world)
    assert current.state == st.R_ACCEPTANCE and current.sync_pr is not None
    assert world.hub.pulls[current.sync_pr] == (f"work/{SLUG}/sync", f"feat/{SLUG}")
    assert world.read(f"feat/{SLUG}", "docs/notes.md") == "the trunk moved\n"
    assert world.read(f"feat/{SLUG}", "src/calc/cube.sh") == CUBE
    assert not world.remote_has(f"work/{SLUG}/sync")
    world.approve(current.acceptance_pr)
    world.run()
    assert request(world).state == st.R_DONE and touches(world) == ["gate1", "gate2"]


def test_a_trunk_that_conflicts_stops_the_request(world):
    world.agents.builds = [GOOD]
    brief = to_brief(world)
    world.commit("trunk", {"src/calc/cube.sh": "cube() { echo other; }\n"})
    world.approve(brief)
    world.run()
    assert request(world).state == st.R_STOPPED
    assert "no longer merge cleanly" in world.hub.said(7)


def test_a_feature_that_fails_on_acceptance_is_not_offered_to_the_owner(world):
    world.agents.builds = [GOOD]
    brief = to_brief(world)
    # Something lands on the trunk that breaks the feature's check once merged in.
    world.commit("trunk", {"tests/unit/test_new.sh": "[ ! -f src/calc/cube.sh ]\n"})
    world.approve(brief)
    world.run()
    assert request(world).state == st.R_STOPPED and request(world).acceptance_pr is None
    assert "the gate refused the result" in world.hub.said(7)


def test_a_problem_ticked_in_the_spot_check_opens_an_escaped_issue(world):
    world.agents.builds = [GOOD]
    acceptance = to_acceptance(world)
    box = "- [ ] problem <!-- factory:sample pr=101 -->"
    assert box in world.hub.bodies[acceptance]
    ticked = box.replace("[ ]", "[x]")
    world.hub.bodies[acceptance] = world.hub.bodies[acceptance].replace(box, ticked)
    world.approve(acceptance)
    world.run()
    assert request(world).state == st.R_DONE
    [escaped] = [i for i in world.hub.issues.values() if "escaped" in i["labels"]]
    assert "#101" in escaped["title"] and "#7" in escaped["body"]
    assert "- [x] problem <!-- factory:sample pr=101 -->" in world.hub.bodies[acceptance]


def test_author_step_splits_routine_and_core_runs_concurrently_and_keeps_partial_progress(
    fx, tmp_path, monkeypatch
):
    monkeypatch.setattr("factory.plan.SMALL_FEATURE", 1)  # so that two components stay mixed
    world = World(fx, tmp_path, feature=False)
    world.hub.file(7, "Add cube", FORM.format(kind="feature"))
    row_core = {
        **ROW_C1, "id": "C2", "statement": "cube 2 is 8", "kind": "tolerance",
        "component": "twice",
        "final": "tests/acceptance/test_c2.sh",
    }
    world.agents.tasks = {"plan": [{**PLAN, "rows": [ROW_C1, row_core], "components": [
        *PLAN["components"], {"name": "twice", "purpose": "Another", "paths": ["src/calc/t.sh"],
                              "depends_on": ["cube"]}]}]}

    barrier = threading.Barrier(2, timeout=5)
    lock = threading.Lock()
    seen_stages: list[str] = []
    core_failed_once = False

    def author(**kw):
        nonlocal core_failed_once
        wt: Path = kw["worktree"]
        with lock:
            seen_stages.append(kw["job"])
            first_core = kw["job"] == "acceptance.agy" and not core_failed_once
            if first_core:
                core_failed_once = True
        if kw["job"] == "acceptance":
            barrier.wait()
            path = wt / C1_PATH
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(C1, encoding="utf-8")
            return AgentResult("any", kw["model"], ok=True, outcome="done",
                               detail={"outcome": "done"}, summary="ok", text="ok")
        if first_core:
            barrier.wait()
            return AgentResult("any", kw["model"], ok=False, failure="error", summary="core err")
        path = wt / row_core["final"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(C2, encoding="utf-8")
        return AgentResult("any", kw["model"], ok=True, outcome="done",
                           detail={"outcome": "done"}, summary="ok", text="ok")

    usual = world.agents._task
    world.agents._task = lambda harness, kw: author(**kw) \
        if kw["job"].startswith("acceptance") else usual(harness, kw)
    world.agents.builds = [GOOD]
    world.run()
    # Routine and core ran concurrently first; C1 was kept so retry authored only core.
    assert seen_stages.count("acceptance") == 1
    assert seen_stages.count("acceptance.agy") == 2
    assert set(seen_stages[:2]) == {"acceptance", "acceptance.agy"}
    assert seen_stages[2] == "acceptance.agy"
    assert request(world).state == st.R_BRIEF
    assert world.read(f"work/{SLUG}/brief", f"specs/{SLUG}/acceptance/test_c1.sh.staged") == C1
    assert world.read(f"work/{SLUG}/brief", f"specs/{SLUG}/acceptance/test_c2.sh.staged") == C2


# -- who judges what Gemini builds -------------------------------------------------------

CORE_PLAN = {**PLAN, "components": [{**PLAN["components"][0], "class": "core"}]}


@pytest.mark.parametrize("plan", [
    CORE_PLAN,
    # A numerical row makes its component core, whatever the planner calls it.
    {**PLAN, "rows": [{**ROW_C1, "kind": "tolerance"}],
     "components": [{**PLAN["components"][0], "class": "routine"}]},
], ids=["declared", "numerical-row"])
def test_what_gemini_builds_is_judged_by_claude(world, plan):
    world.agents.tasks["plan"] = [plan]
    world.agents.builds = [GOOD]
    world.approve(to_brief(world))
    world.run()
    assert request(world).state == st.R_ACCEPTANCE
    ran = {call["job"]: (call["harness"], call["model"]) for call in world.agents.task_calls}
    assert ran["acceptance.agy"] == ("claude", "claude-opus-5-6")
    assert ran["translate.agy"] == ("agy", "gemini-4-neon-high")  # not the author's vendor
    assert "Write" in world.agents.calls("acceptance")[0]["tools"]
    [build], [review] = world.agents.build_calls, world.agents.review_calls
    assert (build["harness"], build["model"]) == ("agy", "gemini-helium-high")
    assert (review["harness"], review["model"]) == ("claude", "claude-opus-5-6")


def test_a_component_given_to_another_builder_has_its_checks_written_again(world):
    world.agents.tasks["plan"] = [PLAN, CORE_PLAN]
    world.agents.tasks["acceptance"] = [write({C1_PATH: C1}), write({C1_PATH: C1 + "# new\n"})]
    brief = to_brief(world)
    world.hub.say(brief, "Treat this as core.")
    world.run()
    assert request(world).state == st.R_BRIEF
    # The row did not change, but Gemini wrote its check and Gemini would now build to it.
    assert [call["harness"] for call in world.agents.calls("acceptance")] == ["agy", "claude"]
    staged = world.read(f"work/{SLUG}/brief", f"specs/{SLUG}/acceptance/test_c1.sh.staged")
    assert staged == C1 + "# new\n"


def test_a_small_mixed_feature_has_one_builder_vendor_and_one_check_author(world):
    twice = {**PLAN["components"][0], "name": "twice", "paths": ["src/calc/t.sh"]}
    core_row = {**ROW_C2, "component": "twice", "kind": "tolerance"}
    world.agents.tasks["plan"] = [{**PLAN, "rows": [ROW_C1, core_row],
                                   "components": [*PLAN["components"], twice]}]
    world.agents.tasks["acceptance"] = [write({C1_PATH: C1, ROW_C2["final"]: C2})]
    world.agents.builds = [GOOD]
    world.approve(to_brief(world))
    assert [call["job"] for call in world.agents.calls("acceptance")] == ["acceptance.agy"]
    assert [call["job"] for call in world.agents.calls("translate")] == ["translate.agy"]
    world.daemon.run(until_idle=True, max_steps=2)
    assert world.agents.build_calls[0]["harness"] == "agy"  # `cube` alone would be Claude's


def test_one_author_writes_every_check_of_its_vendor(world):
    rows = [{**ROW_C1, "id": f"C{n}", "final": f"tests/acceptance/test_c{n}.sh"}
            for n in range(1, 9)]
    world.agents.tasks["plan"] = [{**PLAN, "rows": rows}]
    world.agents.tasks["acceptance"] = [write({row["final"]: C1 for row in rows})]
    to_brief(world)
    assert len(world.agents.calls("acceptance")) == 1


def test_googles_limit_stops_a_gemini_build_and_not_claudes_work(world):
    world.agents.tasks["plan"] = [CORE_PLAN]

    def half(worktree):
        write({"src/calc/cube.sh": "# half written\n"})(worktree)
        return AgentResult("agy", "gemini-helium-high", failure="usage_limit", summary="quota")

    def finish(worktree):
        assert (worktree / "src/calc/cube.sh").read_text() == "# half written\n"
        GOOD(worktree)

    world.agents.builds = [half, finish]
    world.approve(to_brief(world))
    world.run()
    state = world.state("cube", SLUG)
    assert (state.state, state.attempts) == (st.READY, 0) and state.head
    assert world.store.parked("agy") and not world.store.parked("claude")
    assert len(world.agents.build_calls) == 1
    world.store.park("agy", time.time() - 1, "the window reset")
    world.run()
    assert world.state("cube", SLUG).state == st.MERGED
