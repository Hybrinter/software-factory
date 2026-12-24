"""Staged requests: one design to approve, and then one ordinary request after another."""

from __future__ import annotations

import pytest

from conftest import CONTRACT, CUBE
from factory import store as st
from factory.contract import load_contract
from factory.design import check_design, normalise_design, render_design, stage_request
from factory.intake import parse_request
from factory.prompts import DESIGN_SCHEMA, outcomes_of, planner_prompt, with_outcome
from fakes import World, write
from test_council import BOX
from test_pipeline import C1, C1_PATH, FORM, PLAN, ROW_C1
from test_status import on_disk

SLUG = "powers-7"
DBL = 'dbl() { echo $(( $1 * 2 )); }\n'
D1_PATH = "tests/acceptance/test_d1.sh"
D1 = '# D1\n. src/calc/dbl.sh\n[ "$(dbl 4)" = 8 ]\n'
ONE = {"name": "cube", "title": "Cube a number", "kind": "feature",
       "delivers": "A cube function.\n\n### Later\n\nNo doubling yet.", "exit": "cube 3 is 27",
       "try": "Run `cube 3`."}
TWO = {"name": "double", "title": "Double a number", "kind": "feature",
       "delivers": "A double function.", "exit": "dbl 4 is 8", "try": ""}
DESIGN = {"outcome": "plan", "title": "Powers", "headline": "You can cube and double numbers.",
          "summary": "Two functions.", "design": "Each function has a file in `src/calc`.",
          "stages": [ONE, TWO], "questions": [], "assumptions": ["Integers only."]}
PLAN_TWO = {**PLAN, "title": "Double", "summary": "Adds a double function.",
            "interfaces": "`dbl n` in `src/calc/dbl.sh` prints twice n.",
            "rows": [{**ROW_C1, "id": "D1", "statement": "dbl 4 is 8", "component": "dbl",
                      "final": D1_PATH}],
            "components": [{"name": "dbl", "purpose": "The double function",
                            "paths": ["src/calc/dbl.sh"]}]}
PATH = f"specs/{SLUG}/design.md"


@pytest.fixture
def world(fx, tmp_path) -> World:
    world = World(fx, tmp_path, feature=False)
    world.commit("trunk", {".factory/repo.yaml": CONTRACT + "landing: checks\n"})
    world.hub.file(7, "Powers", FORM.format(kind="staged"))
    world.agents.tasks = {"plan": [DESIGN, PLAN, PLAN_TWO],
                          "acceptance": [write({C1_PATH: C1}), write({D1_PATH: D1})]}
    world.agents.builds = [write({"src/calc/cube.sh": CUBE}), write({"src/calc/dbl.sh": DBL})]
    return world


def of(world: World, issue: int = 7) -> st.RequestState:
    return world.store.request("fix", issue)


def go(world: World) -> None:
    world.run(max_steps=200)


def to_design(world: World) -> int:
    go(world)
    assert of(world).state == st.R_BRIEF, of(world).note
    return of(world).brief_pr


def filed(world: World) -> list[tuple[str, int, str]]:
    return [(e["stage"]["name"], e["issue"], e["state"]) for e in world.daemon.filed(of(world))]


def to_stage(world: World) -> int:
    """Approve the design. The issue of the first stage, whose brief is then open."""
    world.approve(to_design(world))
    go(world)
    issue = filed(world)[-1][1]
    assert of(world, issue).state == st.R_BRIEF, of(world, issue).note
    return issue


def prompts(world: World) -> list[str]:
    return [call["prompt"] for call in world.agents.calls("plan")]


def test_a_design_and_then_a_short_brief_for_each_stage(world):
    design = to_design(world)
    assert world.hub.pulls[design] == (f"work/{SLUG}/design", "trunk")
    card, whole = world.hub.bodies[design].split("<details>")
    assert "You can cube and double numbers." in card and "Integers only." in card
    assert "1. **Cube a number** Done when: cube 3 is 27" in card
    assert "2. **Double a number**" in card and "Each function has a file" in whole
    assert "acceptance rows and components" in prompts(world)[0]  # what a stage has, not this
    assert world.read("trunk", PATH) is None and len(world.hub.issues) == 1

    world.approve(design)
    go(world)
    # Only the first stage is filed. It is an ordinary request with a brief of its own.
    assert "Each function has a file" in world.read("trunk", PATH)
    (name, one, state), = filed(world)
    assert (name, state, of(world).state) == ("cube", "open", st.R_BUILDING)
    assert of(world, one).state == st.R_BRIEF and of(world, one).kind == "feature"
    assert world.hub.issues[one]["title"] == "Cube a number (stage 1/2)"
    assert not world.remote_has(f"work/{SLUG}/design")
    planned = prompts(world)[1]
    assert "stage 1 of 2 of a larger work" in planned and PATH in planned
    assert "Done when: cube 3 is 27" in planned and "outcome: redesign" in planned

    world.approve(of(world, one).brief_pr)
    go(world)
    # It landed on that approval, and the next one was planned on what it left.
    assert world.read("trunk", "src/calc/cube.sh") == CUBE
    said = world.hub.said(7)
    assert "Stage 1 of 2 has landed: Cube a number.\n\nTry it: Run `cube 3`." in said
    (_n, two, state) = filed(world)[1]
    assert state == "open" and of(world, two).state == st.R_BRIEF
    assert f"`specs/{of(world, one).slug}/`" in prompts(world)[2]

    world.approve(of(world, two).brief_pr)
    go(world)
    assert world.read("trunk", "src/calc/dbl.sh") == DBL
    assert of(world).state == st.R_DONE and world.hub.issues[7]["state"] == "closed"
    assert "All 2 stages have landed." in world.hub.said(7)
    assert [t["kind"] for t in world.store.touches("fix", SLUG)] == ["gate1"]
    assert not world.hub.labels


def test_a_blocking_question_is_asked_before_the_design_is_shown(world):
    ask = {"question": "Which name?", "options": ["cube", "pow3"], "default": "cube",
           "blocking": True}
    world.agents.tasks["plan"][0] = {**DESIGN, "questions": [ask]}
    go(world)
    assert of(world).state == st.R_QUESTIONS and "1. Which name?" in world.hub.said(7)
    world.hub.say(7, "defaults")
    design = to_design(world)
    assert "Which name? **cube.**" in world.read(world.hub.pulls[design][0], PATH)


def test_a_comment_on_the_design_revises_it(world):
    design = to_design(world)
    three = {**TWO, "name": "triple", "title": "Triple a number"}
    world.agents.tasks["plan"].insert(0, {**DESIGN, "stages": [ONE, TWO, three],
                                          "changed": "A third stage triples."})
    world.hub.say(design, "Triple too.")
    assert to_design(world) == design
    assert "Triple too." in prompts(world)[1] and "outcome: reply" in prompts(world)[1]
    assert "**Changed.** A third stage triples." in world.hub.bodies[design]
    assert "3. **Triple a number**" in world.hub.bodies[design]


def test_a_question_about_the_design_is_answered_and_changes_nothing(world):
    design = to_design(world)
    head = of(world).head
    world.agents.tasks["plan"].insert(0, {"outcome": "reply", "reply": "Yes, integers only."})
    world.hub.say(7, "Only integers?")
    assert to_design(world) == design and of(world).head == head
    assert "Yes, integers only." in world.hub.said(7)
    world.approve(design)
    go(world)
    assert filed(world) == [("cube", 901, "open")]


def test_a_design_with_problems_goes_back_to_its_planner(world):
    world.agents.tasks["plan"].insert(0, {**DESIGN, "stages": [ONE]})
    to_design(world)
    assert "There are 1 stages; there must be 2 to 12." in prompts(world)[1]


def test_an_open_design_follows_the_trunk(world):
    design = to_design(world)
    world.approve(design)  # and then something else lands before the gate looks
    world.commit("trunk", {"notes.txt": "x\n"})
    go(world)
    assert of(world).state == st.R_BRIEF and world.read("trunk", PATH) is None
    assert world.read(f"work/{SLUG}/design", "notes.txt") == "x\n"
    assert "please approve it once more" in world.hub.said(7)
    # Before an approval it moves along without a word.
    world.commit("trunk", {"notes.txt": "y\n"})
    said = world.hub.said(7)
    go(world)
    assert world.read(f"work/{SLUG}/design", "notes.txt") == "y\n" and world.hub.said(7) == said
    world.approve(design)
    go(world)
    assert of(world).state == st.R_BUILDING


def test_the_owner_can_change_the_design_between_stages(world):
    one = to_stage(world)
    other = {**TWO, "title": "Double any number"}
    altered = {**ONE, "title": "Something else"}  # a stage in hand cannot change
    world.agents.tasks["plan"].insert(0, {**DESIGN, "stages": [altered, other],
                                          "changed": "Doubling covers more."})
    world.hub.say(7, "Double negative numbers too.")
    design = to_design(world)
    assert "`cube` (#901): being built now." in prompts(world)[2]
    text = world.read(world.hub.pulls[design][0], PATH)
    assert "Cube a number" in text and "Something else" not in text
    assert "Double any number" in text
    # The stage in hand goes on meanwhile, and the next one waits for the design.
    world.approve(of(world, one).brief_pr)
    go(world)
    assert of(world, one).state == st.R_DONE and len(filed(world)) == 1
    world.approve(design)
    go(world)
    assert [(n, s) for n, _i, s in filed(world)] == [("cube", "landed"), ("double", "open")]
    assert world.hub.issues[filed(world)[1][1]]["title"] == "Double any number (stage 2/2)"


def test_a_stage_can_send_the_design_back_once(world):
    back = {"outcome": "redesign", "reason": "The shell has no integers."}
    changed = {**DESIGN, "stages": [{**ONE, "title": "Cube text"}, TWO], "changed": "Text."}
    world.agents.tasks["plan"] = [DESIGN, back, changed, back, {"outcome": "reply", "reply":
                                  "It has."}, PLAN]
    world.approve(to_design(world))
    go(world)
    assert filed(world) == [("cube", 901, "dropped")] and of(world).state == st.R_BRIEF
    assert world.hub.issues[901]["state"] == "closed"
    assert "The shell has no integers." in world.hub.said(7) + prompts(world)[2]
    world.approve(of(world).brief_pr)
    go(world)
    # The second time the design stood, so that stage's planner has to work with it.
    assert [s for _n, _i, s in filed(world)] == ["dropped", "dropped", "open"]
    assert of(world, 903).state == st.R_BRIEF and "It has." in world.hub.said(7)
    assert "outcome: redesign" in prompts(world)[3] and "outcome: redesign" not in prompts(world)[5]


def test_closing_a_stage_holds_the_ones_after_it(world):
    one = to_stage(world)
    world.hub.issues[one]["state"] = "closed"
    go(world)
    assert filed(world) == [("cube", one, "closed")]
    assert f"#{one} was closed, so the stages after it wait." in world.hub.said(7)
    said = world.hub.said(7)
    go(world)
    assert world.hub.said(7) == said
    # Reopened, it goes on where it was, although the factory itself wrote the request.
    world.hub.issues[one]["state"] = "open"
    world.hub.say(one, "retry")
    go(world)
    assert of(world, one).state == st.R_BRIEF and filed(world) == [("cube", one, "open")]


def test_closing_the_request_closes_its_stage_and_retry_starts_it_again(world):
    one = to_stage(world)
    world.hub.issues[7]["state"] = "closed"
    go(world)  # the message that closes the stage's issue goes out last
    go(world)
    assert of(world).state == of(world, one).state == st.R_STOPPED
    assert world.hub.issues[one]["state"] == "closed"
    world.agents.tasks["plan"].insert(0, PLAN)
    world.agents.tasks["acceptance"].insert(0, write({C1_PATH: C1}))
    world.hub.issues[7]["state"] = "open"
    world.hub.say(7, "retry")
    go(world)
    assert [s for _n, _i, s in filed(world)] == ["dropped", "open"]
    assert of(world, 902).state == st.R_BRIEF


def test_only_a_stage_may_be_a_request_the_factory_wrote(world):
    to_stage(world)
    world.hub.file(50, "Mine", FORM.format(kind="feature"), author="factory-agent[bot]")
    go(world)
    assert of(world, 50) is None


def test_a_council_can_design(world):
    world.hub.file(7, "Powers", FORM.format(kind="staged") + BOX.format("x"))
    world.agents.tasks["council"] = [DESIGN]
    world.agents.tasks["plan"].insert(1, {"base": "A", "why": "Good.", "points": [],
                                          "questions": []})
    design = to_design(world)
    assert "1. **Cube a number**" in world.hub.bodies[design]
    assert "rows" not in world.agents.calls("council")[0]["schema"]["properties"]


def test_the_stage_is_found_again_if_the_daemon_stopped_after_filing_it(world):
    world.approve(to_design(world))
    save = world.daemon.take_on

    def stopped(*_args):
        world.daemon.take_on = save
        raise RuntimeError("stopped")

    world.daemon.take_on = stopped
    with pytest.raises(RuntimeError):
        go(world)
    assert 901 in world.hub.issues and filed(world) == []
    world.daemon = world.start()
    go(world)
    assert filed(world) == [("cube", 901, "open")] and len(world.hub.issues) == 2


def test_the_design_and_the_nightly_and_owner_changes(world):
    """Its pull request is followed by the request alone, and it has no branch to check."""
    design = to_design(world)
    calls = world.gate_calls
    world.approve(design)
    assert world.daemon.owner_changes() is False and world.gate_calls == calls


def test_the_status_page_shows_where_the_stages_stand(world):
    status = on_disk(world)
    design = to_design(world)

    def shown() -> dict:
        return next(r for r in status.snapshot(fresh=True)["requests"] if r["issue"] == 7)

    now = shown()
    assert now["title"] == "Powers" and now["brief"]["number"] == design
    assert now["brief"]["opened_at"] and now["brief"]["closed_at"] is None
    assert [s["state"] for s in now["stages"]] == ["planned", "planned"]
    world.approve(design)
    go(world)
    now = shown()
    assert now["brief"]["closed_at"] and now["waiting"] is None
    assert [(s["title"], s["state"], s["issue"]) for s in now["stages"]] == [
        ("Cube a number", "open", 901), ("Double a number", "planned", None)]


# -- the document itself -------------------------------------------------------------------


def problems(begun: tuple = (), **changed) -> str:
    return " ".join(check_design(normalise_design({**DESIGN, **changed}),
                                 load_contract(CONTRACT), list(begun)))


def test_what_is_wrong_with_a_design():
    assert problems() == ""
    assert "`design` is empty" in problems(design=" ")
    assert "two stages have this name" in problems(stages=[ONE, ONE])
    assert "`exit` is empty" in problems(stages=[ONE, {**TWO, "exit": ""}])
    assert "lower-case" in problems(stages=[ONE, {**TWO, "name": "The Second"}])
    assert "`kind` must be" in problems(stages=[ONE, {**TWO, "kind": "explore"}])
    assert "cannot be an analysis" in problems(stages=[ONE, {**TWO, "kind": "analysis"}])
    assert "come first and keep their names: `double`" in problems(begun=(TWO,))


def test_a_stage_reads_as_a_request_whatever_the_design_says():
    design = normalise_design(DESIGN)
    issue = {"number": 9, "title": "t", "body": "<!-- m -->\n\n"
             + stage_request(design, 1, SLUG, 7, "fix")}
    asked = parse_request(issue)
    assert (asked.kind, asked.target, asked.council) == ("feature", "fix", False)
    assert "No doubling yet." in asked.what and "stage 1 of 2 of #7" in asked.what
    assert asked.why == DESIGN["headline"]


def test_the_design_document_is_the_same_each_time():
    design = normalise_design(DESIGN)
    text = render_design(design, 7)
    assert text == render_design(normalise_design(DESIGN), 7) and text.endswith("\n")
    assert "### 1. Cube a number" in text and "- Done when: cube 3 is 27" in text


def test_a_council_or_a_first_design_cannot_reply():
    contract = load_contract(CONTRACT)
    assert "outcome: reply" not in planner_prompt(contract, "staged", "Powers")
    assert outcomes_of(DESIGN_SCHEMA) == ("plan", "decline")
    assert outcomes_of(with_outcome(DESIGN_SCHEMA, "reply"))[-1] == "reply"
