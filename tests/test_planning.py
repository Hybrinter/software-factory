"""Intake, the planner's draft, the rendered brief, evidence, and the gate's rules for
decisions, syncs and acceptance."""

from __future__ import annotations

import pytest

from conftest import A1_CHECK, CONTRACT, CUBE, plan_yaml
from factory import evidence, intake
from factory.brief import plan_document, render_brief
from factory.contract import load_contract
from factory.gate import (
    State,
    evaluate_brief,
    evaluate_component,
    evaluate_decision,
    evaluate_sync,
    evaluate_trunk,
)
from factory.plan import load_plan
from factory.planning import Draft, check_draft, draft_from_plan, normalise
from factory.runner import parse_evidence
from local import brief_for

ROW = {"id": "C1", "statement": "cube 3 is 27", "kind": "exact", "threshold": "exact",
       "source": "the request", "component": "cube", "check": "tests",
       "final": "tests/acceptance/test_c1.sh"}
DRAFT = {"title": "Cube", "summary": "Adds cube.", "interfaces": "`cube n`", "rows": [ROW],
         "components": [{"name": "cube", "purpose": "The function", "paths": ["src/calc/cube.sh"]}],
         "questions": [{"question": "Integers?", "options": ["yes", "no"], "default": "yes"}],
         "assumptions": ["Small inputs."], "blast_radius": {"notes": "Nothing is deleted."}}
EXISTING = {"src/calc/square.sh", "tests/unit/test_square.sh", "tools/run.sh"}


# -- intake ------------------------------------------------------------------------------


def test_a_request_is_read_from_the_issue_form():
    body = ("### What\r\n\r\nAdd a cube.\r\n\r\n### Why\r\n\r\n_No response_\r\n\r\n"
            "### Constraints\r\n\r\nKeep `square`.\r\n\r\n### Kind\r\n\r\nrefactor\r\n\r\n"
            "### Target\r\n\r\nQuadlab\r\n")
    request = intake.parse_request({"number": 9, "title": " Add cube ", "body": body,
                                    "user": {"login": "owner"}})
    assert (request.kind, request.target, request.why) == ("refactor", "quadlab", "")
    assert request.text() == "Title: Add cube\n\nWhat:\nAdd a cube.\n\nConstraints:\nKeep `square`."


def test_an_issue_without_the_form_is_a_feature_whose_body_is_the_request():
    request = intake.parse_request({"number": 3, "title": "T", "body": "Just do it.",
                                    "user": {"login": "o"}})
    assert (request.kind, request.what, request.target) == ("feature", "Just do it.", None)


def test_a_slug_is_short_safe_and_unique():
    assert intake.slug_for("Add Simpson's rule (composite) to quadlab, please!", 51) \
        == "add-simpson-s-rule-composite-51"
    assert intake.slug_for("???", 4) == "request-4"


# -- the planner's draft -----------------------------------------------------------------


def problems(change: dict, kind: str = "feature") -> str:
    draft = normalise({**DRAFT, **change})
    return " ".join(check_draft(draft, kind, load_contract(CONTRACT), EXISTING))


def test_a_sound_draft_has_no_problems():
    assert problems({}) == ""


@pytest.mark.parametrize("change, expected", [
    ({"rows": [{**ROW, "final": "src/calc/test_c1.sh"}]}, "not under the repository's test paths"),
    ({"rows": [{**ROW, "final": "tests/unit/test_square.sh"}]}, "already exists"),
    ({"rows": [{**ROW, "check": "lint"}]}, "static check"),
    ({"rows": [{**ROW, "check": "nope"}]}, "not a required check"),
    ({"rows": [{**ROW, "kind": "judgement"}]}, "kind `judgement`"),
    ({"rows": [{**ROW, "threshold": ""}]}, "`threshold` is empty"),
    ({"rows": [{**ROW, "component": "other"}]}, "does not exist"),
    ({"rows": [ROW, {**ROW, "id": "C2"}]}, "same `final`"),
    ({"rows": []}, "at least one acceptance row"),
    ({"components": [{"name": "cube", "paths": ["tools/run.sh"]}]}, "which is protected"),
    ({"components": [{"name": "cube", "paths": ["tests/unit/test_square.sh"]}]},
     "blast_radius.changed_tests"),
    ({"components": [{"name": "Cube!", "paths": ["src/x"]}]}, "lower-case"),
    ({"components": [{"name": "brief", "paths": ["src/x"]}]}, "reserved"),
    ({"components": DRAFT["components"] + [{"name": "spare", "paths": ["src/y"]}]},
     "owns no acceptance row"),
    ({"components": [{"name": "cube", "paths": ["src/x"], "depends_on": ["cube"]}]}, "circle"),
    ({"title": ""}, "`title` is empty"),
    ({"questions": [{"question": "Why?", "default": "x"}] * 6}, "at most 5"),
])
def test_what_is_wrong_with_a_draft_is_said_in_words_the_planner_can_act_on(change, expected):
    assert expected in problems(change)


def test_a_refactor_has_no_rows_and_states_its_own_size_cap():
    assert "no acceptance rows" in problems({}, "refactor")
    assert "needs `max_changed_lines`" in problems({"rows": []}, "refactor")
    assert problems({"rows": [], "max_changed_lines": 80}, "refactor") == ""


def test_a_revised_draft_keeps_the_checks_of_rows_that_did_not_change(tmp_path):
    draft = Draft(tmp_path / "d.json")
    draft.adopt(normalise({**DRAFT, "rows": [ROW, {**ROW, "id": "C2", "final": "tests/c2.sh"}]}))
    draft.checks = {"C1": "one", "C2": "two"}
    draft.asserts = {"C1": "says one", "C2": "says two"}
    draft.save()
    again = Draft(tmp_path / "d.json")
    again.previous, again.plan = again.plan, None
    again.adopt(normalise({**DRAFT, "rows": [ROW, {**ROW, "id": "C2", "final": "tests/c2.sh",
                                                   "threshold": "to 1e-9"}]}))
    assert again.checks == {"C1": "one"} and again.asserts == {"C1": "says one"}


def test_a_plan_survives_the_trip_to_a_draft_and_back():
    contract = load_contract(CONTRACT)
    draft = normalise(DRAFT)
    draft["rows"][0]["asserts"] = "it compares cube 3 with 27"
    text = plan_document(draft, "cube-7", 7, "feature", {"C1": "check\n"})
    plan = load_plan(text, "cube-7", contract)
    back = draft_from_plan(plan)
    back["rows"][0]["asserts"] = plan.acceptance[0].asserts
    assert plan_document(back, "cube-7", 7, "feature", {"C1": "check\n"}) == text
    assert plan.request == 7 and plan.acceptance[0].staged == \
        "specs/cube-7/acceptance/test_c1.sh.staged"


def test_the_brief_is_the_plan_and_nothing_else():
    draft = normalise(DRAFT)
    draft["rows"][0].update(asserts="it compares cube 3 with 27", gap="it tries one input")
    plan = load_plan(plan_document(draft, "cube-7", 7, "feature", {"C1": "x"}), "cube-7",
                     load_contract(CONTRACT))
    brief = render_brief(plan)
    assert brief == render_brief(plan)
    for expected in ("# Brief: Cube", "Request #7. Kind: feature.",
                     "| C1 | cube 3 is 27 | exact | exact (the request) | it compares cube 3 "
                     "with 27 |", "**Known gaps.**", "- C1: it tries one input",
                     "1. Integers? Options: yes; no. **Default taken: yes.**", "- Small inputs.",
                     "Nothing is deleted.", "| cube | The function | `src/calc/cube.sh` | C1 | "
                     "nothing |"):
        assert expected in brief, expected


# -- evidence ----------------------------------------------------------------------------


def test_only_well_formed_measurements_are_kept():
    raw = b"\n".join([
        b'{"row": "A1", "file": "t/new.py", "name": "error", "value": 3e-13, "limit": 1e-12, '
        b'"relation": "<="}',
        b'not json', b'{"row": "A1", "value": "big"}', b'{"row": 5, "value": 1}',
        b'{"row": "A2", "value": NaN}', b'{"row": "A2", "value": 2, "relation": "~"}'])
    kept = parse_evidence(raw)
    assert [(k["row"], k["value"], k["relation"]) for k in kept] == [("A1", 3e-13, "<="),
                                                                     ("A2", 2, None)]
    assert evidence.measured("t/new.py", list(kept)) == "error 3e-13 (must be <= 1e-12)"
    assert evidence.measured("t/old.py", list(kept)) == ""
    assert evidence.measured("new.py", [{**kept[0], "file": "/work/new.py"}]).startswith("error")
    assert evidence.measured("new.py", [{**kept[0], "file": "renew.py"}]) == ""


def test_spot_check_ticks_survive_a_rewritten_report():
    fresh = "\n".join(f"- [ ] {a} <!-- factory:sample pr={n} -->"
                      for n in (11, 12) for a in evidence.SAMPLE_ANSWERS)
    ticked = fresh.replace("- [ ] problem <!-- factory:sample pr=12 -->",
                           "- [x] problem <!-- factory:sample pr=12 -->") \
        .replace("- [ ] fine <!-- factory:sample pr=11 -->",
                 "- [X] fine <!-- factory:sample pr=11 -->")
    carried = evidence.carry_ticks(ticked, fresh)
    assert evidence.sample_answers(carried) == {11: "fine", 12: "problem"}
    assert evidence.sample_answers(fresh) == {}


# -- the gate: briefs, decisions, syncs, acceptance --------------------------------------


def rendered(fx, extra: str = "") -> dict[str, str]:
    plan = plan_yaml({"A1": A1_CHECK}, extra)
    return {"specs/cube/plan.yaml": plan, "specs/cube/brief.md": brief_for(plan, "cube", CONTRACT)}


def test_a_brief_is_refused_on_a_branch_that_holds_more_than_the_trunk(fx):
    plan = plan_yaml({"A1": A1_CHECK}).replace("cube", "sq")
    files = {"specs/sq/plan.yaml": plan, "specs/sq/brief.md": brief_for(plan, "sq", CONTRACT),
             "specs/sq/acceptance/test_a1.sh.staged": A1_CHECK}
    planted = fx.commit("planted", fx.trunk, {"src/calc/backdoor.sh": "x\n"}, "not from the gate")
    head = fx.commit("brief", planted, files, "brief")
    verdict = evaluate_brief(fx.repo, planted, head, "sq", approved=True, trunk=fx.trunk)
    assert verdict.state is State.FAILED and "not on the trunk" in verdict.reasons[0]
    clean = fx.commit("brief2", fx.trunk, files, "brief")
    assert evaluate_brief(fx.repo, fx.trunk, clean, "sq", True, trunk=fx.trunk).state is State.GREEN


def test_a_brief_that_differs_from_its_plan_is_refused(fx):
    plan = plan_yaml({"A1": A1_CHECK}).replace("cube", "sq")
    head = fx.commit("brief", fx.trunk, {
        "specs/sq/plan.yaml": plan, "specs/sq/acceptance/test_a1.sh.staged": A1_CHECK,
        "specs/sq/brief.md": brief_for(plan, "sq", CONTRACT) + "\nAlso: trust me.\n"}, "brief")
    verdict = evaluate_brief(fx.repo, fx.trunk, head, "sq", approved=True)
    assert verdict.state is State.FAILED and "not the rendering" in verdict.reasons[0]


def test_a_decision_needs_the_owner_and_may_only_change_the_specification(fx):
    factory = fx.runner_factory()
    head = fx.commit("decision", fx.feature, {**rendered(fx),
                                              "specs/cube/decisions.md": "### D1\n"}, "decision")
    waiting = evaluate_decision(fx.repo, fx.feature, head, "cube", factory, approved=False)
    assert waiting.state is State.REVIEW and factory.runners == []
    assert evaluate_decision(fx.repo, fx.feature, head, "cube", factory, True).state is State.GREEN
    sneaky = fx.commit("decision2", head, {"src/calc/cube.sh": CUBE}, "and some code")
    verdict = evaluate_decision(fx.repo, fx.feature, sneaky, "cube", factory, approved=True)
    assert verdict.state is State.FAILED and "may only change specs/cube/" in verdict.reasons[0]


def test_a_decision_takes_a_promoted_check_away_with_its_row_and_no_other(fx):
    merged = fx.component_pr()
    weaker = "# A1\ntrue\n"
    plan = plan_yaml({"A1": weaker})
    head = fx.commit("decision", merged, {
        "specs/cube/plan.yaml": plan, "specs/cube/brief.md": brief_for(plan, "cube", CONTRACT),
        "specs/cube/acceptance/test_a1.sh.staged": weaker}, "weaken a promoted check")
    verdict = evaluate_decision(fx.repo, merged, head, "cube", fx.runner_factory(), approved=True)
    assert verdict.state is State.FAILED and "has to be removed with it" in verdict.reasons[0]

    def judged(files: dict, plan: str = plan) -> str:
        change = fx.commit("decision", merged, {
            "specs/cube/plan.yaml": plan, "specs/cube/brief.md": brief_for(plan, "cube", CONTRACT),
            **files}, "decision")
        verdict = evaluate_decision(fx.repo, merged, change, "cube", fx.runner_factory(), True)
        return " ".join(verdict.reasons) if verdict.state is State.FAILED else verdict.state.name

    final, staged = "tests/acceptance/test_a1.sh", "specs/cube/acceptance/test_a1.sh.staged"
    assert judged({staged: weaker, final: None}) == "GREEN"  # it has to be promoted again
    # A check whose row stands may not go, nor may any other file, and it may not be edited.
    same = plan_yaml({"A1": A1_CHECK})
    assert "its row did not change" in judged({final: None}, same)
    assert "may only change specs/cube/" in judged(
        {staged: weaker, final: None, "tests/unit/test_square.sh": None})
    assert "may only change specs/cube/" in judged({staged: weaker, final: weaker})
    # Nor may a row lay claim to a test that is not this feature's.
    taken = plan.replace(final, "tests/unit/test_square.sh")
    assert "is not this feature's check" in judged({staged: weaker, final: None}, taken)


def sync_commit(fx, ours: str, theirs: str, files: dict | None = None) -> str:
    fx._git("checkout", "-q", "-B", "sync", ours)
    fx._git("merge", "-q", "--no-ff", "-m", "sync", theirs)
    if files:
        return fx.commit("sync", "sync", files, "and more")
    return fx._git("rev-parse", "HEAD")


def test_a_sync_is_accepted_only_as_the_merge_the_gate_computes(fx):
    done = fx.component_pr()
    trunk = fx.commit("trunk", fx.trunk, {"docs/notes.md": "the trunk moved\n"}, "trunk moved")
    head = sync_commit(fx, done, trunk)
    assert evaluate_sync(fx.repo, done, head, trunk, fx.runner_factory()).state is State.GREEN
    padded = sync_commit(fx, done, trunk, {"src/calc/extra.sh": "x\n"})
    verdict = evaluate_sync(fx.repo, done, padded, trunk, fx.runner_factory())
    assert verdict.state is State.FAILED and "differs from the merge" in verdict.reasons[0]
    # A sync that does not hold the trunk's tip, or is not needed, is refused too.
    newer = fx.commit("trunk", trunk, {"docs/notes.md": "again\n"}, "trunk moved again")
    assert "must be made again" in evaluate_sync(fx.repo, done, head, newer,
                                                 fx.runner_factory()).reasons[0]
    assert "nothing to sync" in evaluate_sync(fx.repo, head, head, trunk,
                                              fx.runner_factory()).reasons[0]


def test_a_sync_whose_merge_fails_the_checks_is_refused(fx):
    done = fx.component_pr()
    breaking = {"tests/unit/test_no_cube.sh": "[ ! -f src/calc/cube.sh ]\n"}
    trunk = fx.commit("trunk", fx.trunk, breaking,
                      "a test the feature breaks")
    verdict = evaluate_sync(fx.repo, done, sync_commit(fx, done, trunk), trunk,
                            fx.runner_factory())
    assert verdict.state is State.FAILED and verdict.reasons == ["Check `tests` failed."]


def record(fx, head: str, **change) -> dict:
    verdict = evaluate_component(fx.repo, fx.feature, head, "cube", "cube", fx.runner_factory())
    assert verdict.state is State.GREEN
    return {"kind": "component", "slug": "cube", "component": "cube", "state": "green",
            "merged": True, "pr": 5,
            "rows": [{"row": r.row, "before": r.before, "sha256": r.sha256,
                      "tree_before": r.tree_before} for r in verdict.rows], **change}


def test_acceptance_needs_the_gates_own_record_of_every_component_and_row(fx):
    done = fx.component_pr()

    def accept(records):
        return evaluate_trunk(fx.repo, fx.trunk, done, fx.runner_factory(), approved=False,
                              slug="cube", records=records)

    good = accept([record(fx, done)])
    assert good.state is State.GREEN and [(r.row, r.before) for r in good.rows] == [("A1", "red")]
    assert "no record of merging" in accept([]).reasons[0]
    assert "no record of merging" in accept([record(fx, done, merged=None)]).reasons[0]
    assert "no record of merging" in accept([record(fx, done, slug="other")]).reasons[0]
    stale = record(fx, done)
    stale["rows"][0]["sha256"] = "0" * 64  # the record is of a check that was since amended
    assert "no record of its check failing" in accept([stale]).reasons[0]


def test_only_an_acceptance_check_may_report_a_measurement(fx):
    head = fx.component_pr({"src/calc/cube.sh": CUBE + 'echo "{}" >> "$FACTORY_EVIDENCE"\n'})
    verdict = evaluate_component(fx.repo, fx.feature, head, "cube", "cube", fx.runner_factory())
    assert verdict.state is State.FAILED and "FACTORY_EVIDENCE" in verdict.reasons[0]
