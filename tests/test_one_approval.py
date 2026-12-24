"""`landing: checks`: a feature lands on the approval of its brief when every check passes,
and waits for the owner when something says the checks are not enough. And the cards the
owner decides from."""

from __future__ import annotations

import base64

import pytest

from conftest import A1_CHECK, CONTRACT, CUBE, plan_yaml
from factory import evidence, rulesets, service
from factory import store as st
from factory.brief import render_card
from factory.contract import ContractError, load_contract
from factory.gate import RowRecord, State, Verdict, checks_holds, open_defect
from factory.github import GitHubError
from factory.plan import load_plan
from factory.planning import draft_from_plan, normalise, without_card
from factory.prompts import planner_prompt
from factory.report import measure
from factory.runner import Outcome
from factory.service import CHECK_NAME, GateService, Kind, Target
from fakes import TARGET, World, write
from test_pipeline import C1, C1_PATH, FORM, GOOD, PLAN, ROW_C1

CHECKS = CONTRACT + "landing: checks\n"
RED = [RowRecord("A1", "tests", "red")]


def merged(**over) -> dict:
    return {"kind": "component", "slug": "cube", "component": "cube", "state": "green",
            "merged": True, "approved": False, "pr": 101, "target": "fix", **over}


def event(name: str, day: int, ref: str = "#9") -> dict:
    return {"kind": "landing", "event": name, "ref": ref, "target": "fix",
            "at": f"2026-01-{day:02d}T00:00:00+0000"}


def accepted(day: int, approved: bool = True) -> dict:
    return {"kind": "acceptance", "state": "green", "merged": True, "approved": approved,
            "slug": "old", "target": "fix", "pr": day, "at": f"2026-01-{day:02d}T00:00:00+0000"}


def holds(changed=("src/calc/cube.sh",), rows=RED, records=(), flagged=frozenset(),
          text: str | None = None) -> list[str]:
    contract = load_contract(CHECKS)
    plan = load_plan(text or plan_yaml({"A1": A1_CHECK}), "cube", contract)
    return checks_holds(plan, contract, list(changed), rows, [merged(), *records], flagged)


# -- the rule ------------------------------------------------------------------------


def test_a_contract_names_one_of_three_ways_to_land():
    assert load_contract(CHECKS).landing == "checks"
    with pytest.raises(ContractError, match="landing: must be 'approve', 'auto' or 'checks'"):
        load_contract(CONTRACT + "landing: never\n")


def test_a_feature_that_passed_every_check_needs_nothing_more():
    assert holds() == []
    # What the brief itself approved is not asked about again.
    assert holds(["src/calc/cube.sh", "specs/cube/plan.yaml", "tests/acceptance/test_a1.sh"]) == []


def test_a_path_the_contract_keeps_for_the_owner_waits_unless_it_was_reviewed():
    path = ["src/io/read.sh"]
    assert holds(path) == ["`src/io/read.sh`: this path always needs the owner"]
    assert holds(path, records=[merged(approved=True)]) == []
    assert holds(["src/io/a.sh", "src/io/b.sh"])[0].endswith(", and 1 more")
    assert "no automerge rule" in holds(["Makefile"])[0]


def test_a_check_the_doctor_flagged_does_not_count():
    assert "no required check of kind property" in holds(flagged=frozenset({"props"}))[0]


@pytest.mark.parametrize("rows", [[], [RowRecord("A1", "tests", "not shown red")]])
def test_a_check_never_seen_to_fail_is_not_enough(rows):
    assert holds(rows=rows) == ["A1 was not shown to fail before the work"]


@pytest.mark.parametrize("name", ["reverted", "escaped", "problem"])
def test_a_defect_brings_the_owner_back_until_they_approve_a_landing(name):
    assert name in holds(records=[event(name, 5)])[0]
    assert holds(records=[event(name, 5), accepted(6, approved=False)])
    assert holds(records=[event(name, 5), accepted(6)]) == []
    assert holds(records=[accepted(4), event(name, 5)])
    assert open_defect([{**event(name, 5), "at": "?"}, accepted(6)])  # no date: it stays open
    assert open_defect([event(name, 5)], "another") is None


def test_a_closed_acceptance_is_not_a_defect():
    """Work is closed because it is no longer wanted, as a trial is."""
    assert holds(records=[event("rejected", 5)]) == []


def test_an_analysis_always_waits():
    text = 'version: 1\nslug: cube\nkind: analysis\ncomponents:\n' \
           '  - {name: report, paths: ["reports/**"], rows: []}\n' \
           'judgements:\n  - {row: J1, statement: "Whether it grows"}\n'
    contract = load_contract(CHECKS + 'report: {build: "true", output: reports/}\n')
    plan = load_plan(text, "cube", contract)
    assert checks_holds(plan, contract, [], [], []) == ["an analysis never lands automatically"]
    assert "**You will judge**\n\n- J1: Whether it grows" in render_card(plan, contract)


# -- the gate ------------------------------------------------------------------------


class GitHub:
    """The calls `handle` makes. `ci` is how each look finds the repository's own check."""

    def __init__(self, pull: dict, ci: list | None = None) -> None:
        self.data, self.ci = pull, ci
        self.checks: list[tuple[str, str]] = []
        self.tries, self.body = 0, ""

    def pull(self, number: int) -> dict:
        return self.data

    def report_check(self, name, sha, conclusion, title, summary) -> None:
        self.checks.append((conclusion, title))

    def request(self, method: str, path: str, body=None):
        if path == "/rules/branches/trunk":
            return 200, [{"type": "deletion"}, {
                "type": "required_status_checks", "parameters": {"required_status_checks": [
                    {"context": CHECK_NAME}, {"context": "CI passed"}]}}]
        if method == "PATCH":
            self.body = body["body"]
        return 200, {}

    def status_state(self, sha: str, name: str):
        assert name == "CI passed"  # the gate never waits for itself
        return self.ci[0]

    def merge(self, number: int, sha: str) -> tuple[bool, str]:
        self.tries += 1
        if self.ci and self.ci[0] is not True:
            return False, "Required status check \"CI passed\" is expected."
        return True, "merged"


def decided(fx, tmp_path, monkeypatch, *, records=(), approved=False, ci=None, fails=False,
            contract=CHECKS):
    trunk = fx.commit("trunk", "trunk", {".factory/repo.yaml": contract}, "contract")
    head = fx.commit("feat/cube", trunk, {
        "specs/cube/brief.md": "# Cube\n", "specs/cube/plan.yaml": plan_yaml({"A1": A1_CHECK}),
        "specs/cube/acceptance/test_a1.sh.staged": A1_CHECK,
        "src/calc/cube.sh": CUBE, "tests/acceptance/test_a1.sh": A1_CHECK}, "feature")
    hub = GitHub({"number": 50, "state": "open", "base": {"ref": "trunk"}, "body": "",
                  "head": {"ref": "feat/cube", "sha": head}}, ci)
    gate = GateService.__new__(GateService)
    gate.config, gate.state, gate.mirror = TARGET, tmp_path / "state", fx.repo
    gate.runners, gate.github = [], hub
    for entry in (merged(), *records):
        gate.append({"repo": TARGET.repo, **entry})
    found = Verdict(State.GREEN, "Acceptance of cube", rows=RED,
                    outcomes=[Outcome("tests", "test", fx.repo.tree(head), 0, 1.0)])
    gate.decide = lambda pull: (Target(Kind.ACCEPTANCE, slug="cube"), found, head, approved)

    def observe():
        if fails:
            raise GitHubError(502, "bad gateway")

    gate.observe = observe
    rests: list[float] = []

    def rest(seconds):
        rests.append(seconds)
        if ci and len(ci) > 1:
            ci.pop(0)

    monkeypatch.setattr(service.time, "sleep", rest)
    return gate.handle(50)[1], hub, rests


def test_the_gate_lands_it_and_says_why(fx, tmp_path, monkeypatch):
    verdict, hub, _ = decided(fx, tmp_path, monkeypatch)
    assert verdict.merged is True and verdict.hold is None
    assert hub.checks == [("success", "green: Acceptance of cube")]
    assert "You approved the brief and every check passes" in hub.body
    assert "Approving this pull request" not in hub.body


@pytest.mark.parametrize("over, why", [
    ({"records": [event("escaped", 5)]}, "a defect got through"),
    ({"fails": True}, "the landing record could not be read"),
])
def test_the_gate_holds_it_and_says_why(fx, tmp_path, monkeypatch, over, why):
    verdict, hub, _ = decided(fx, tmp_path, monkeypatch, **over)
    assert verdict.merged is None and hub.tries == 0
    conclusion, title = hub.checks[0]  # GitHub does not count this one as passed
    assert conclusion == "action_required" and why in title and why in verdict.hold
    assert f"This needs your approval: {why}" in hub.body


def test_an_approval_lands_what_was_held(fx, tmp_path, monkeypatch):
    verdict, hub, _ = decided(fx, tmp_path, monkeypatch, records=[event("escaped", 5)],
                              approved=True)
    assert verdict.merged is True and hub.checks[0][0] == "success"


def test_an_approval_is_still_needed_where_the_contract_says_so(fx, tmp_path, monkeypatch):
    verdict, hub, _ = decided(fx, tmp_path, monkeypatch, contract=CONTRACT)
    assert verdict.merged is None and hub.tries == 0


def test_the_gate_waits_for_the_repositorys_own_ci(fx, tmp_path, monkeypatch):
    verdict, hub, rests = decided(fx, tmp_path, monkeypatch, ci=[None] * 8 + [True])
    assert verdict.merged is True and verdict.refused is None
    assert rests == [service.AWAIT_EVERY_S] * 8


def test_the_gate_gives_up_when_that_ci_failed(fx, tmp_path, monkeypatch):
    verdict, hub, _ = decided(fx, tmp_path, monkeypatch, ci=[None, None, False])
    assert not verdict.merged and "CI passed" in verdict.refused and hub.tries == 2 + 5


def test_the_gate_does_not_wait_for_ever(fx, tmp_path, monkeypatch):
    monkeypatch.setattr(service, "AWAIT_S", 0)
    verdict, hub, _ = decided(fx, tmp_path, monkeypatch, ci=[None])
    assert not verdict.merged and hub.tries == 5


# -- the daemon ----------------------------------------------------------------------


def start(fx, tmp_path, contract: str = CHECKS, plan: dict = PLAN) -> World:
    fx.commit("trunk", "trunk", {".factory/repo.yaml": contract}, "contract")
    fx._git("checkout", "-q", "--detach")
    world = World(fx, tmp_path, feature=False)
    world.hub.file(7, "Add cube", FORM.format(kind="feature"))
    world.agents.tasks = {"plan": [plan], "acceptance": [write({C1_PATH: C1})]}
    world.agents.builds = [GOOD]
    world.run()
    return world


def test_a_feature_goes_from_request_to_trunk_on_one_approval(fx, tmp_path):
    world = start(fx, tmp_path)
    brief = world.store.request("fix", 7).brief_pr
    assert "it lands without asking you again" in world.hub.bodies[brief]
    world.approve(brief)
    world.run()
    request = world.store.request("fix", 7)
    assert request.state == st.R_DONE and world.read("trunk", "src/calc/cube.sh") == CUBE
    assert [t["kind"] for t in world.store.touches("fix", request.slug)] == ["gate1"]
    said = world.hub.said(7)
    assert "every check passed, and you had approved the brief (`landing: checks`)" in said
    assert "It took 1 action(s) from you: gate1." in said and "landing: auto" not in said


@pytest.mark.parametrize("verdict, note, said", [
    ({"hold": "a defect got through" + evidence.HELD}, "every check passed; waiting",
     "It needs you because a defect got through."),
    ({"refused": "CI passed failed"}, "every check passed, but GitHub would not merge it",
     "GitHub would not merge it: CI passed failed"),
])
def test_the_owner_hears_why_a_feature_waits(fx, tmp_path, verdict, note, said):
    world = start(fx, tmp_path)
    judge = world.daemon._judge

    def judged(target, number):
        if world.hub.pulls[number][1] != "trunk":
            return judge(target, number)
        return {"state": "green", "merged": None, "reasons": [], **verdict}

    world.daemon._judge = judged
    world.approve(world.store.request("fix", 7).brief_pr)
    world.run()
    request = world.store.request("fix", 7)
    assert request.state == st.R_ACCEPTANCE and request.note.startswith(note)
    assert world.hub.said(7).count(said) == 1


# -- around it -----------------------------------------------------------------------


def test_the_trunks_ruleset_stops_asking_for_a_review():
    review = next(r for r in rulesets.definitions(TARGET, 42, "checks")[1]["rules"]
                  if r["type"] == "pull_request")["parameters"]
    assert review["required_approving_review_count"] == 0

    class Contents:
        def request(self, method, path):
            return 200, {"content": base64.b64encode(CHECKS.encode()).decode()}

    assert rulesets.trunk_landing(TARGET, Contents()) == "checks"


def test_the_weekly_report_does_not_count_towards_what_is_already_on():
    records = [{**accepted(3), "landing": {"mode": "checks"}}]
    assert measure(st.Store(":memory:"), records, ["fix"], 0, 1)["landing"]["fix"]["checks"]


# -- the cards -----------------------------------------------------------------------


def test_the_brief_card_says_what_to_decide_and_nothing_else():
    contract = load_contract(CONTRACT)
    text = plan_yaml({"A1": A1_CHECK}).replace("component: cube, check", "statement: "
                                               + "very " * 60 + "long, component: cube, check")
    plan = load_plan(text + "assumptions: [one, two, three, four]\nquestions:\n"
                     '  - {question: "Which way?", options: [up, down], default: up}\n'
                     "summary: What it does.\n", "cube", contract)
    card = render_card(plan, contract)
    assert card.startswith("**What it does.**\n")  # no headline: the summary stands in
    assert "very ...\n" in card and len(card) < 900
    assert "- Which way? **up**\n- one\n- two\n- 2 smaller one(s)" in card
    assert "- Changes existing tests: `tests/unit/test_square.sh`" in card


def test_the_card_says_which_part_will_need_the_owner_again():
    contract = load_contract(CONTRACT)
    text = plan_yaml({"A1": A1_CHECK}).replace('"src/io/**"', '"src/io/a.sh", "src/io/b.sh"')
    card = render_card(load_plan(text, "cube", contract), contract)
    assert "- Needs your approval again once built, `src/io/a.sh`, `src/io/b.sh`: this path " \
           "always needs the owner\n" in card
    assert "src/calc" not in card  # a pattern may hold paths of both sorts


def test_the_planners_short_words_reach_both_cards_and_change_no_plan(fx, tmp_path):
    plan = {**PLAN, "headline": "You can cube a number.",
            "rows": [{**ROW_C1, "short": "Cubes 3 exactly"}]}
    world = start(fx, tmp_path, CONTRACT, plan)
    request = world.store.request("fix", 7)
    card, whole = world.hub.bodies[request.brief_pr].split("<details>")
    assert card.startswith("**You can cube a number.**") and "- C1: Cubes 3 exactly\n" in card
    assert "Nothing is deleted, no dependency is added and no existing test changes." in card
    assert "Cubes 3 exactly" not in whole and "without asking you again" not in card
    kept = load_plan(world.read(f"work/{request.slug}/brief", f"specs/{request.slug}/plan.yaml"),
                     request.slug, load_contract(CONTRACT))
    again = normalise(draft_from_plan(kept))
    assert again["headline"] == "You can cube a number."
    assert without_card(again) == without_card(normalise(PLAN))
    assert "`headline`" in planner_prompt(load_contract(CONTRACT), "feature", "Cube.")

    world.approve(request.brief_pr)
    world.run()
    card, whole = world.hub.bodies[world.store.request("fix", 7).acceptance_pr].split("<details>")
    assert "**You can cube a number.**" in card
    assert "- \u2705 C1: Cubes 3 exactly **27 (must be == 27)**" in card
    assert "- \u2705 All 3 of the repository's checks" in card and "Built as in the brief." in card
    assert "## Acceptance rows" in whole and "Approving this pull request" in card


def test_the_card_shows_the_number_nearest_its_limit():
    rows = [("a", 5, 5, "=="), ("b", 1e-9, 1e-6, "<="), ("c", 1.95, 1.9, ">="), ("d", 1, None, ""),
            ("e", 501, 500, ">=")]
    found = [{"file": "t.py", "name": n, "value": v, "limit": limit, "relation": r}
             for n, v, limit, r in rows]
    assert evidence.tightest("t.py", found) == "1.95 (must be >= 1.9)"
    assert evidence.tightest("t.py", found[:1]) == "5 (must be == 5)"
    assert evidence.tightest("other.py", found) == ""


def test_the_acceptance_card_shows_what_failed_and_what_differs(fx):
    contract = load_contract(CONTRACT)
    plan = load_plan(plan_yaml({"A1": A1_CHECK}), "cube", contract)
    card = "\n".join(evidence.card(
        plan, contract, [Outcome("tests", "test", "t", 1, 1.0)], [], {}, "# D\n\n### D1: Looser\n",
        ["Row A1: its check was amended"], ["src/old.sh"], [], "2 files."))
    assert "- \u274c A1" in card and "- \u274c Failing: `tests`" in card
    assert "**Not as in the brief you approved**\n\n- D1: Looser\n- Row A1" in card
    assert "- Deleted: `src/old.sh`" in card and "Built as in the brief" not in card
