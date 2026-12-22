"""Science and reuse: data kept outside git, reports that must come out of their build
again, analysis and explore requests, the audit archive, and onboarding a repository."""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import CONTRACT, Fixture
from factory import audit, data, evidence, report
from factory import store as st
from factory.agents import AgentResult
from factory.brief import plan_document, render_brief
from factory.contract import ContractError, load_contract
from factory.doctor import audit as doctor
from factory.gate import State, evaluate_component, evaluate_trunk
from factory.onboard import find_data
from factory.plan import PlanError, load_plan
from factory.planning import check_draft, draft_from_plan, normalise
from factory.prompts import builder_prompt, planner_prompt
from factory.reviewing import reviewer_prompt
from factory.runner import Outcome
from factory.service import GateService, Kind, Target
from fakes import TARGET, TOKEN, World, write
from local import UnsafeLocalRunner, brief_for

VALUES = "1\n2\n3\n6\n"
REPORT_SH = """\
# Sums the reference values and writes the report.
mkdir -p reports
total=0
n=0
while read -r v; do total=$((total + v)); n=$((n + 1)); done < data/ref/values.txt
printf '# Sums\\n\\n## J1\\n\\nThe %s values sum to %s.\\n' "$n" "$total" > reports/sums.md
"""
GOOD_REPORT = "# Sums\n\n## J1\n\nThe 4 values sum to 12.\n"
TYPED_REPORT = GOOD_REPORT.replace("12", "13")  # a number nobody computed
PLAN = """\
version: 1
slug: sums
kind: analysis
title: Sum of the reference values
summary: Sums the reference values and reports the total.
components:
  - {name: report, paths: ["src/stats/**", "reports/**"], rows: [],
     purpose: "The script that writes the report"}
judgements:
  - {row: J1, statement: "Whether the reference values sum to more than ten"}
"""
FORM = "### What\n\n{what}\n\n### Why\n\n_No response_\n\n### Constraints\n\n" \
       "_No response_\n\n### Kind\n\n{kind}\n"


def science_contract(digest: str | None, extra: str = "") -> str:
    """The fixture's contract with a data directory, a report and rules for both."""
    text = CONTRACT
    if digest:
        text = text.replace("  seed_env: FACTORY_SEED\n", "  seed_env: FACTORY_SEED\n"
                            f"  data:\n    - {{path: data/ref/, sha256: {digest}}}\n")
    text = text.replace("automerge:\n", 'automerge:\n  - {paths: ["src/stats/**"], needs: '
                        '[static, test]}\n  - {paths: ["reports/**"], needs: [static]}\n')
    return text + 'report: {build: "sh src/stats/report.sh", output: reports/, rtol: 1e-6}\n' \
        + extra


def put_data(root: Path, values: str = VALUES) -> str:
    (root / "data" / "ref").mkdir(parents=True, exist_ok=True)
    (root / "data" / "ref" / "values.txt").write_text(values)
    return data.tree_digest(root / "data" / "ref")


@pytest.fixture
def lab(fx: Fixture):
    """The fixture repository with reference data on the host, a contract that names it
    and a report, and the approved brief of an analysis."""
    digest = put_data(fx.data_root)
    contract = science_contract(digest)
    trunk = fx.commit("trunk", "trunk", {".factory/repo.yaml": contract}, "science")
    feature = fx.commit("sfeature", trunk, {
        "specs/sums/plan.yaml": PLAN, "specs/sums/brief.md": brief_for(PLAN, "sums", contract),
    }, "brief")
    return SimpleNamespace(fx=fx, trunk=trunk, feature=feature, digest=digest,
                           contract=contract)


def component(lab, files: dict | None = None, base: str | None = None) -> str:
    files = {"src/stats/report.sh": REPORT_SH, "reports/sums.md": GOOD_REPORT} \
        if files is None else files
    return lab.fx.commit("swork", base or lab.feature, files, "report")


def judge(lab, head: str, **more):
    return evaluate_component(lab.fx.repo, lab.feature, head, "sums", "report",
                              lab.fx.runner_factory(), **more)


# -- the contract ------------------------------------------------------------------------


def test_a_contract_says_how_a_report_is_built():
    contract = load_contract(science_contract("ab" * 32))
    spec = contract.report
    assert (spec.build, spec.output, spec.rtol, spec.atol, spec.timeout_s) == \
        ("sh src/stats/report.sh", "reports/", 1e-6, 0.0, 1800)
    assert spec.holds("reports/sums.md") and not spec.holds("reports.md")
    assert load_contract(CONTRACT).report is None
    assert load_contract(CONTRACT + 'report: {build: "make report", output: out/}\n') \
        .report.rtol == 1e-9


@pytest.mark.parametrize("section, expected", [
    ('report: {build: "x"}', "missing 'output'"),
    ('report: {output: reports/}', "missing 'build'"),
    ('report: {build: "x", output: reports}', "ending in '/'"),
    ('report: {build: "x", output: ../out/}', "plain path"),
    ('report: {build: "x", output: specs/reports/}', "protects"),
    ('report: {build: "x", output: reports/, rtol: 1.5}', "rtol"),
    ('report: {build: "x", output: reports/, timeout: soon}', "report.timeout"),
])
def test_a_report_section_that_cannot_work_is_refused(section, expected):
    with pytest.raises(ContractError) as caught:
        load_contract(CONTRACT + section + "\n")
    assert expected in " ".join(caught.value.problems)


@pytest.mark.parametrize("entry, expected", [
    ("{path: data/ref, sha256: " + "a" * 64 + "}", "ending in '/'"),
    ("{path: /srv/data/, sha256: " + "a" * 64 + "}", "inside the repository"),
    ("{path: data/ref/, sha256: abc}", "factory data hash"),
    ("{path: data/*/, sha256: " + "a" * 64 + "}", "wildcard"),
])
def test_a_data_entry_that_cannot_work_is_refused(entry, expected):
    text = CONTRACT.replace("  seed_env: FACTORY_SEED\n",
                            f"  seed_env: FACTORY_SEED\n  data:\n    - {entry}\n")
    with pytest.raises(ContractError) as caught:
        load_contract(text)
    assert expected in " ".join(caught.value.problems)


def test_data_directories_may_not_overlap_and_nothing_in_git_may_sit_in_one():
    text = CONTRACT.replace(
        "  seed_env: FACTORY_SEED\n", "  seed_env: FACTORY_SEED\n  data:\n"
        f"    - {{path: data/, sha256: {'a' * 64}}}\n"
        f"    - {{path: data/ref/, sha256: {'b' * 64}}}\n")
    with pytest.raises(ContractError) as caught:
        load_contract(text)
    assert "overlaps" in " ".join(caught.value.problems)
    contract = load_contract(science_contract("AB" * 32))
    assert contract.environment.data[0].sha256 == "ab" * 32  # compared in one case
    assert contract.is_protected("data/ref/values.txt") and contract.is_data("data/ref/x/y")
    assert not contract.is_protected("data/other.txt")


# -- data on the host --------------------------------------------------------------------


def test_the_hash_of_a_data_directory_covers_names_and_bytes(tmp_path):
    first = put_data(tmp_path)
    folder = tmp_path / "data" / "ref"
    assert data.tree_digest(folder) == first  # the same content, the same hash
    (folder / "values.txt").write_text(VALUES.replace("6", "7"))
    changed = data.tree_digest(folder)
    assert changed != first
    (folder / "values.txt").rename(folder / "numbers.txt")
    assert data.tree_digest(folder) not in (first, changed)
    (folder / "sub").mkdir()
    (folder / "sub" / "more.txt").write_text("x")
    assert data.problem(folder, first).startswith(f"`{folder}` does not hold what the contract")


def test_a_data_directory_must_be_plain_files(tmp_path):
    put_data(tmp_path)
    folder = tmp_path / "data" / "ref"
    (folder / "link.txt").symlink_to(folder / "values.txt")
    assert "symbolic link" in data.problem(folder, "0" * 64)
    assert "is not a directory" in data.problem(tmp_path / "absent", "0" * 64)


def test_an_unchanged_listing_is_not_hashed_again_and_a_changed_file_is(tmp_path, monkeypatch):
    digest = put_data(tmp_path)
    folder, cache = tmp_path / "data" / "ref", tmp_path / "state" / "hashes.json"
    assert data.problem(folder, digest, cache) is None
    assert json.loads(cache.read_text())[str(folder)]["sha256"] == digest
    monkeypatch.setattr(data, "tree_digest", lambda root: pytest.fail("hashed again"))
    assert data.problem(folder, digest, cache) is None
    monkeypatch.undo()
    time.sleep(0.01)
    (folder / "values.txt").write_text(VALUES.replace("6", "9"))  # the same size, new bytes
    assert "does not hold what the contract states" in data.problem(folder, digest, cache)


def test_a_check_sees_the_data_and_does_not_run_on_other_data(lab):
    fx = lab.fx
    reads = {"tests/unit/test_data.sh": '[ "$(wc -l < data/ref/values.txt)" -eq 4 ]\n'}
    verdict = judge(lab, component(lab, {**reads, "src/stats/report.sh": REPORT_SH}))
    assert verdict.state is State.GREEN, verdict.markdown()

    put_data(fx.data_root, VALUES + "9\n")  # the host's copy is no longer what was approved
    verdict = judge(lab, component(lab))
    assert verdict.state is State.FAILED
    assert all("did not run: data for `data/ref/`" in reason for reason in verdict.reasons)
    fx.data_root = None
    runner = UnsafeLocalRunner(fx.repo, None, load_contract(lab.contract), None)
    outcome = runner.run(load_contract(lab.contract).check("tests"), fx.repo.tree(lab.trunk))
    assert "no data directory is set" in outcome.error


def test_a_builder_cannot_put_a_file_where_data_is_mounted(lab):
    verdict = judge(lab, component(lab, {"src/stats/report.sh": REPORT_SH, "reports/sums.md":
                                    GOOD_REPORT, "data/ref/values.txt": "100\n"}))
    assert verdict.state is State.FAILED
    assert any("data/ref/values.txt" in reason for reason in verdict.reasons)


# -- the report at the gate --------------------------------------------------------------


def test_a_report_that_comes_out_of_its_build_merges(lab):
    verdict = judge(lab, component(lab))
    assert verdict.state is State.GREEN, verdict.markdown()
    assert [o.check_id for o in verdict.outcomes] == ["lint", "tests", "props", "report"]
    rebuilt = verdict.outcomes[-1]
    assert rebuilt.kind == "rebuild" and "1 text file(s) and 3 number(s)" in rebuilt.tail
    assert verdict.report["same"] and verdict.report["paths"] == ["reports/sums.md"]
    assert "| `report` | rebuild | pass |" in verdict.markdown()


def test_a_typed_number_stops_the_change_and_says_which(lab):
    verdict = judge(lab, component(lab, {"src/stats/report.sh": REPORT_SH,
                                    "reports/sums.md": TYPED_REPORT}))
    assert verdict.state is State.FAILED and verdict.reasons == ["Check `report` failed."]
    assert "`reports/sums.md`, line 5: committed 13, the build gives 12" in \
        verdict.outcomes[-1].tail
    assert verdict.report["same"] is False
    assert "committed 13, the build gives 12" in verdict.markdown()


def test_typed_words_and_files_the_build_does_not_write_stop_the_change(lab):
    verdict = judge(lab, component(lab, {
        "src/stats/report.sh": REPORT_SH, "reports/notes.md": "Looks good to me.\n",
        "reports/sums.md": GOOD_REPORT + "\nThis is a significant result.\n"}))
    assert verdict.state is State.FAILED
    tail = verdict.outcomes[-1].tail
    assert "`reports/notes.md` is committed but the build did not write it." in tail
    assert ("`reports/sums.md`, line 7: the text the build wrote is not the committed text. "
            "Committed: \"This is a significant result.\". The build wrote: nothing") in tail


def test_a_build_that_fails_stops_the_change(lab):
    verdict = judge(lab, component(lab, {"src/stats/report.sh": "echo no data >&2\nexit 3\n",
                                    "reports/sums.md": GOOD_REPORT}))
    assert verdict.state is State.FAILED and verdict.reasons == ["Check `report` failed."]
    assert verdict.outcomes[-1].exit_code == 3 and "no data" in verdict.outcomes[-1].tail


def test_the_reports_output_is_not_counted_as_work(lab):
    lines = "".join(f"echo 'line {n}' >> reports/sums.md\n" for n in range(60))
    script = "mkdir -p reports\n: > reports/sums.md\nfor n in $(seq 0 59); do " \
             "echo \"line $n\" >> reports/sums.md; done\n"
    long_report = "".join(f"line {n}\n" for n in range(60))
    verdict = judge(lab, component(lab, {"src/stats/report.sh": script,
                                    "reports/sums.md": long_report}))
    assert verdict.state is State.GREEN, verdict.markdown()
    assert verdict.changed_lines == 3  # the script; the cap of 40 is not met by the output
    verdict = judge(lab, component(lab, {"src/stats/report.sh": lines,
                                    "reports/sums.md": long_report}))
    assert verdict.state is State.FAILED and "the cap is 40" in verdict.reasons[0]


def test_an_analysis_is_accepted_only_with_its_report_rebuilt(lab):
    fx = lab.fx
    done = fx.commit("sdone", lab.feature, {"src/stats/report.sh": REPORT_SH,
                                            "reports/sums.md": GOOD_REPORT}, "merged")
    verdict = evaluate_trunk(fx.repo, lab.trunk, done, fx.runner_factory(), approved=False,
                             slug="sums")
    assert verdict.state is State.GREEN, verdict.markdown()
    assert verdict.outcomes[-1].check_id == "report" and verdict.report["same"]

    # The script changed after the report was written: no component touched the output,
    # so the stale copy is caught here.
    stale = fx.commit("sstale", done, {
        "src/stats/report.sh": REPORT_SH.replace("total + v", "total + v + 1")}, "drift")
    verdict = evaluate_trunk(fx.repo, lab.trunk, stale, fx.runner_factory(), approved=False,
                             slug="sums")
    assert verdict.state is State.FAILED
    assert "committed 12, the build gives 16" in verdict.outcomes[-1].tail

    missing = fx.commit("smissing", lab.feature, {"src/stats/report.sh": REPORT_SH}, "no copy")
    verdict = evaluate_trunk(fx.repo, lab.trunk, missing, fx.runner_factory(), approved=False,
                             slug="sums")
    assert verdict.state is State.FAILED
    assert "The build wrote `reports/sums.md`, which is not committed." in \
        verdict.outcomes[-1].tail


def test_an_owner_change_to_a_report_is_held_to_the_same_rule(lab):
    fx = lab.fx
    trunk = fx.commit("trunk2", lab.trunk, {"src/stats/report.sh": REPORT_SH,
                                            "reports/sums.md": GOOD_REPORT}, "landed")
    edited = fx.commit("owner", trunk, {"reports/sums.md": TYPED_REPORT}, "by hand")
    verdict = evaluate_trunk(fx.repo, trunk, edited, fx.runner_factory(), approved=True)
    assert verdict.state is State.FAILED and "committed 13" in verdict.outcomes[-1].tail
    other = fx.commit("owner2", trunk, {"docs/notes.md": "more notes\n"}, "docs")
    verdict = evaluate_trunk(fx.repo, trunk, other, fx.runner_factory(), approved=True)
    assert verdict.state is State.GREEN
    assert "report" not in [o.check_id for o in verdict.outcomes]  # not touched, not rebuilt


def test_doctor_hashes_the_data_and_builds_the_report_again(lab):
    fx = lab.fx
    trunk = fx.commit("trunk2", lab.trunk, {"src/stats/report.sh": REPORT_SH,
                                            "reports/sums.md": GOOD_REPORT}, "landed")
    found = doctor(fx.repo, trunk, fx.runner_factory(), data_root=fx.data_root)
    assert found.healthy, found.text()
    assert "data/ref/" in found.text() and "holds what the contract states" in found.text()
    assert "Report\n  `sh src/stats/report.sh`: 1 text file(s)" in found.text()
    assert "nothing is committed under `reports/` yet" in doctor(
        fx.repo, lab.trunk, fx.runner_factory(), data_root=fx.data_root).text()

    stale = fx.commit("trunk3", trunk, {"reports/sums.md": TYPED_REPORT}, "drift")
    found = doctor(fx.repo, stale, fx.runner_factory(), data_root=fx.data_root)
    assert not found.healthy and found.rebuild_failed
    assert "FLAGGED: `sh src/stats/report.sh`" in found.text() and "committed 13" in found.text()

    put_data(fx.data_root, "5\n")
    found = doctor(fx.repo, trunk, fx.runner_factory(), data_root=fx.data_root)
    assert not found.healthy and not found.checks  # nothing is run on the wrong data
    assert "No check was run" in found.text()
    assert "no data directory is set" in doctor(fx.repo, trunk, fx.runner_factory()).text()


# -- the plan and the brief of an analysis -----------------------------------------------


def test_an_analysis_plan_names_what_the_owner_will_judge(lab):
    contract = load_contract(lab.contract)
    plan = load_plan(PLAN, "sums", contract)
    assert [(j.row, j.statement) for j in plan.judgements] == \
        [("J1", "Whether the reference values sum to more than ten")]
    brief = render_brief(plan)
    assert "Request" not in brief.splitlines()[2] and "Kind: analysis." in brief
    assert "## The report, and what only you can judge" in brief
    assert "| J1 | Whether the reference values sum to more than ten |" in brief
    assert "an analysis never lands without you" in brief
    assert "No row is checked by a test." in brief


@pytest.mark.parametrize("change, expected", [
    (lambda text: text.replace("judgements:\n  - {row: J1, statement: \"Whether the reference "
                               "values sum to more than ten\"}\n", ""),
     "an analysis needs at least one conclusion"),
    (lambda text: text.replace('"reports/**"', '"docs/**"'), "may write the report's output"),
    (lambda text: text.replace("kind: analysis", "kind: feature"),
     "only an analysis has rows for the owner's judgement"),
    (lambda text: text + "  - {row: J1, statement: \"Again\"}\n", "duplicate row"),
    (lambda text: text.replace("components:\n", "components:\n  - {name: extra, paths: "
                               '["src/calc/**"], rows: []}\n'),
     "owns no acceptance row and does not write the report"),
])
def test_an_analysis_plan_that_cannot_work_is_refused(lab, change, expected):
    with pytest.raises(PlanError) as caught:
        load_plan(change(PLAN), "sums", load_contract(lab.contract))
    assert expected in " ".join(caught.value.problems)


def test_an_analysis_needs_a_contract_that_says_how_the_report_is_built():
    with pytest.raises(PlanError) as caught:
        load_plan(PLAN, "sums", load_contract(CONTRACT))
    assert "an analysis needs `report`" in " ".join(caught.value.problems)


DRAFT = {"outcome": "plan", "title": "Sum of the reference values",
         "summary": "Sums the reference values and reports the total.", "interfaces": "",
         "rows": [], "judgements": [{"id": "J1", "statement": "Whether the  values\nsum to "
                                                             "more than ten"}],
         "components": [{"name": "report", "purpose": "The script that writes the report",
                         "paths": ["src/stats/**", "reports/**"]}],
         "blast_radius": {}, "questions": [], "assumptions": []}


def test_a_planners_analysis_is_checked_and_survives_the_trip_to_a_plan(lab):
    contract = load_contract(lab.contract)
    draft = normalise(DRAFT)
    assert draft["judgements"] == [{"id": "J1", "statement": "Whether the values sum to more "
                                                             "than ten"}]
    assert check_draft(draft, "analysis", contract, set()) == []
    text = plan_document(draft, "sums", 7, "analysis", {})
    plan = load_plan(text, "sums", contract)
    assert plan.kind == "analysis" and plan.judgements[0].row == "J1" and plan.request == 7
    assert draft_from_plan(plan)["judgements"] == draft["judgements"]


@pytest.mark.parametrize("change, kind, expected", [
    ({"judgements": []}, "analysis", "at least one entry in `judgements`"),
    ({"judgements": [{"id": "j1", "statement": "x"}]}, "analysis", "an id is a capital letter"),
    ({"judgements": [{"id": "J1", "statement": ""}]}, "analysis", "`statement` is empty"),
    ({"judgements": [{"id": "J1", "statement": "a"}, {"id": "J1", "statement": "b"}]},
     "analysis", "the id is used twice"),
    ({"components": [{"name": "report", "purpose": "p", "paths": ["src/stats/**"]}]},
     "analysis", "No component may write under `reports/`"),
    ({"components": [*DRAFT["components"], {"name": "extra", "purpose": "p",
                                            "paths": ["src/calc/extra.sh"]}]},
     "analysis", "owns no acceptance row and does not write the report"),
    ({}, "feature", "Only an analysis has `judgements`"),
    ({"max_changed_lines": 50}, "refactor", "Only an analysis has `judgements`"),
])
def test_what_is_wrong_with_an_analysis_draft_is_said(lab, change, kind, expected):
    problems = check_draft(normalise({**DRAFT, **change}), kind, load_contract(lab.contract),
                           set())
    assert any(expected in problem for problem in problems), problems


def test_an_analysis_cannot_be_planned_where_no_report_is_declared():
    problems = check_draft(normalise(DRAFT), "analysis", load_contract(CONTRACT), set())
    assert any("has no `report` section" in problem for problem in problems)


def test_the_workers_are_told_about_the_report_and_the_data(lab):
    contract = load_contract(lab.contract)
    plan = load_plan(PLAN, "sums", contract)
    asked = planner_prompt(contract, "analysis", "Sum the values.")
    assert "## An analysis" in asked and "`reports/**`" in asked and "`judgements`" in asked
    assert "Reference data is mounted read-only at `data/ref/`" in asked
    assert "## An analysis" not in planner_prompt(contract, "feature", "Add a cube.")
    told = builder_prompt(contract, plan, "report", "the brief")
    assert "## The report" in told and "`sh src/stats/report.sh`" in told
    assert "- J1: Whether the reference values sum to more than ten" in told
    assert "relative tolerance of 1e-06" in told and "fix the seed in the analysis code" in told
    assert "outside `reports/`" in told and "It writes the report of an analysis" in told
    assert "Reference data is mounted read-only at `data/ref/`" in told
    review = reviewer_prompt(plan, "report", "the brief", {}, "diff", report_output="reports/")
    assert "typed in as a literal" in review and "`special_cased_inputs`" in review
    assert "## The report" not in reviewer_prompt(plan, "report", "the brief", {}, "diff")


# -- the evidence report -----------------------------------------------------------------


def acceptance_report(lab, head: str, **more) -> tuple[str, object]:
    fx = lab.fx
    contract = load_contract(lab.contract)
    verdict = evaluate_trunk(fx.repo, lab.trunk, head, fx.runner_factory(), approved=False,
                             slug="sums")
    body = evidence.report(
        fx.repo, lab.trunk, head, load_plan(PLAN, "sums", contract), contract,
        state=verdict.state.value, reasons=verdict.reasons, outcomes=verdict.outcomes,
        rows=verdict.rows, seed=verdict.seed, merged={}, samples=[], rebuilt=verdict.report,
        **more)
    return body, verdict


def test_the_owner_is_shown_the_report_and_what_to_judge(lab):
    done = lab.fx.commit("sdone", lab.feature, {
        "src/stats/report.sh": REPORT_SH, "reports/sums.md": GOOD_REPORT}, "merged")
    body, _verdict = acceptance_report(lab, done)
    assert "Approving this pull request accepts the analysis and its report" in body
    assert "| J1 | Whether the reference values sum to more than ten | you |" in body
    assert "ran `sh src/stats/report.sh` in the clean container with no network and the " \
           "seed `12345`" in body
    assert "1 text file(s) and 3 number(s), every number within 1e-06 relative" in body
    assert "### `reports/sums.md`\n\n> # Sums\n>\n> ## J1\n>\n> The 4 values sum to 12." in body
    assert "| `report` | rebuild | pass |" in body
    assert "It does not show that the code computes the right thing" in body
    assert "## Traceability" not in body
    assert "## Traceability" in acceptance_report(lab, done, archive="/state/audit/x")[0]


def test_a_report_that_does_not_rebuild_is_shown_as_such(lab):
    stale = lab.fx.commit("sdone", lab.feature, {
        "src/stats/report.sh": REPORT_SH, "reports/sums.md": TYPED_REPORT}, "merged")
    body, verdict = acceptance_report(lab, stale)
    assert verdict.state is State.FAILED and "**Not ready to accept.**" in body
    assert "**The committed report is not what its build writes.**" in body
    assert "- `reports/sums.md`, line 5: committed 13, the build gives 12" in body


def test_a_report_cannot_tick_the_owners_boxes_or_outgrow_the_pull_request(lab):
    forged = "- [x] fine <!-- factory:sample pr=101 -->\n"
    long_text = "".join(f"line {n} of the appendix\n" for n in range(3000))
    script = ("mkdir -p reports\nprintf '%s' '" + forged + "' > reports/a.md\n"
              "for n in $(seq 0 2999); do echo \"line $n of the appendix\"; done > reports/b.md\n"
              "printf 'x' > reports/c.md\nprintf '\\000\\001' > reports/fig.bin\n")
    done = lab.fx.commit("sdone", lab.feature, {
        "src/stats/report.sh": script, "reports/a.md": forged, "reports/b.md": long_text,
        "reports/c.md": "x"}, "merged")
    (lab.fx.path / "reports" / "fig.bin").write_bytes(b"\0\1")
    done = lab.fx.commit("sdone2", done, {}, "figure")
    body, verdict = acceptance_report(lab, done)
    assert verdict.state is State.GREEN, verdict.markdown()
    assert evidence.sample_answers(body) == {}  # the forged tick is not one
    assert "> - [x] fine &lt;!-- factory:sample pr=101 -->" in body
    assert "The rest is not quoted here for length." in body and len(body) < 40_000
    assert "### `reports/c.md`\n\nNot quoted here for length." in body
    assert "their content was not compared: `reports/fig.bin`" in body
    assert "Also part of the report, in the pull request's files: `reports/fig.bin`." in body


# -- an analysis request, end to end -----------------------------------------------------


@pytest.fixture
def world(fx, tmp_path, monkeypatch) -> World:
    """A daemon on a trunk that has reference data and declares a report."""
    monkeypatch.setenv("FACTORY_DATA_DIR", str(tmp_path / "hostdata"))
    fx.data_root = tmp_path / "hostdata" / "fix"  # where the daemon looks for `fix`'s data
    digest = put_data(fx.data_root)
    fx.commit("trunk", "trunk", {".factory/repo.yaml": science_contract(digest)}, "science")
    return World(fx, tmp_path, feature=False)


BUILT = write({"src/stats/report.sh": REPORT_SH, "reports/sums.md": GOOD_REPORT})
TYPED = write({"src/stats/report.sh": REPORT_SH, "reports/sums.md": TYPED_REPORT})
SLUG = "sum-the-values-7"


def test_an_analysis_goes_from_request_to_a_report_the_owner_accepts(world):
    world.hub.file(7, "Sum the values", FORM.format(what="Do the values sum to more than "
                                                    "ten?", kind="analysis"))
    world.agents.tasks = {"plan": [DRAFT]}
    world.agents.builds = [TYPED, BUILT]
    world.run()
    request = world.store.request("fix", 7)
    assert request.state == st.R_BRIEF, request.note
    assert "## An analysis" in world.agents.calls("plan")[0]["prompt"]
    assert world.agents.calls("plan")[0]["data"][0].target == "/work/data/ref"
    assert not world.agents.calls("acceptance")  # no row, so no check to write
    brief = world.hub.bodies[request.brief_pr]
    assert "| J1 | Whether the values sum to more than ten |" in brief and "Gate 1" in brief

    world.approve(request.brief_pr)
    world.run()
    # The first build typed a total. The gate said which number, and the builder heard.
    first, second = world.agents.build_calls
    assert first["data"][0].writable is False
    assert str(first["data"][0].source).endswith("hostdata/fix/data/ref")
    assert "## The report" in first["prompt"]
    assert "committed 13, the build gives 12" in second["prompt"]
    request = world.store.request("fix", 7)
    assert request.state == st.R_ACCEPTANCE, request.note
    body = world.hub.bodies[request.acceptance_pr]
    assert "| J1 | Whether the values sum to more than ten | you |" in body
    assert "> The 4 values sum to 12." in body and "| `report` | rebuild | pass |" in body
    assert world.read("trunk", "reports/sums.md") is None  # an analysis waits for the owner

    world.approve(request.acceptance_pr)
    world.run()
    assert world.store.request("fix", 7).state == st.R_DONE
    assert world.read("trunk", "reports/sums.md") == GOOD_REPORT
    assert [t["kind"] for t in world.store.touches("fix", SLUG)] == ["gate1", "gate2"]
    merged = [r for r in world.records if r["kind"] == "component" and r["merged"]]
    assert merged[0]["report"]["same"] is True


def test_work_does_not_start_on_data_that_is_not_what_the_contract_states(world):
    put_data(world.fx.data_root, "1\n")
    world.hub.file(7, "Sum the values", FORM.format(what="Sum them.", kind="analysis"))
    world.agents.tasks = {"plan": [DRAFT]}
    with pytest.raises(RuntimeError) as caught:
        world.run()
    assert "does not hold what the contract states" in str(caught.value)
    assert "factory data check --target fix" in str(caught.value)
    assert not world.agents.task_calls


# -- an explore request ------------------------------------------------------------------

FOUND = {"outcome": "findings", "summary": "The values sum to 12, so yes.",
         "findings": "- `explore/sum.sh` adds the four values: 12.\n- Not tried: weights.",
         "followup": {"kind": "analysis", "title": "Report the sum",
                      "what": "A report of the sum\nof the reference values.",
                      "why": "It is quoted elsewhere.", "constraints": ""}}


def explorer(files: dict[str, str], answer: dict = FOUND):
    def script(kw):
        write(files)(kw["worktree"])
        return answer
    return script


def test_an_exploration_answers_on_the_issue_and_merges_nothing(world):
    world.hub.file(9, "Do the values sum past ten", FORM.format(what="Do they?", kind="explore"))
    world.agents.tasks = {"explore": [explorer({
        "explore/sum.sh": "echo 12\n", "explore/empty.txt": "", ".mcp.json": ""})]}
    trunk = world.fx.repo.commit("refs/heads/trunk")
    world.run()
    slug = "do-the-values-sum-past-ten-9"
    request = world.store.request("fix", 9)
    assert (request.state, request.kind) == (st.R_DONE, "explore")
    assert world.read(f"work/{slug}/explore", "explore/sum.sh") == "echo 12\n"
    # An empty file of the explorer's own is kept; the sandbox's at the top is not.
    assert world.read(f"work/{slug}/explore", "explore/empty.txt") == ""
    assert world.read(f"work/{slug}/explore", ".mcp.json") is None
    assert world.fx.repo.commit("refs/heads/trunk") == trunk and not world.hub.pulls
    said = world.hub.said(9)
    assert said.startswith("Exploring this.") and said.count("Exploring this.") == 1
    assert "\n\n**Findings.** The values sum to 12, so yes." in said
    assert "- `explore/sum.sh` adds the four values: 12." in said
    assert f"[`work/{slug}/explore`](https://github.com/o/r/tree/work/{slug}/explore)" in said
    assert "- Kind: `analysis`\n- Title: Report the sum" in said
    assert "> A report of the sum\n> of the reference values." in said
    assert "Why:\n\n> It is quoted elsewhere." in said and "Constraints:" not in said
    assert "No check, reviewer or gate confirmed any of it." in said
    assert world.hub.issues[9]["state"] == "closed"
    assert world.store.touches("fix", slug) == [] and "decision-needed" not in said
    call = world.agents.calls("explore")[0]
    assert call["model"] == "gemini-helium-high" and "Do they?" in call["prompt"]
    assert f"`work/{slug}/explore`" in call["prompt"] and call["data"][0].target == "/work/data/ref"
    assert not world.agents.build_calls and not world.agents.calls("plan")
    # The week's report counts it apart from what landed.
    text = report.weekly(world.store, [], ["fix"], 0, time.time() + 60)
    assert "No feature landed." in text and "1 exploration(s) were answered" in text


def test_an_exploration_that_changed_nothing_has_no_branch_and_may_propose_nothing(world):
    world.hub.file(9, "Look", FORM.format(what="Look.", kind="explore"))
    world.agents.tasks = {"explore": [{**FOUND, "followup": {"kind": "none"}}]}
    world.run()
    said = world.hub.said(9)
    assert "there is no scratch branch" in said and "**No follow-up is proposed.**" in said
    assert not world.remote_has("work/look-9/explore")


def test_an_explorers_credential_is_never_published(world):
    world.hub.file(9, "Look", FORM.format(what="Look.", kind="explore"))
    world.agents.tasks = {"explore": [explorer({"explore/env.txt": f"token {TOKEN}\n"})]}
    world.run()
    assert world.store.request("fix", 9).state == st.R_STOPPED
    assert "held a credential" in world.hub.said(9) and TOKEN not in world.hub.said(9)
    assert not world.remote_has("work/look-9/explore")


def test_an_exploration_stopped_before_its_reply_replies_once_without_running_again(world):
    world.hub.file(9, "Look", FORM.format(what="Look.", kind="explore"))
    world.agents.tasks = {"explore": [explorer({"explore/a.txt": "a\n"})]}
    daemon = world.daemon
    usual = daemon.explore_reply
    daemon.explore_reply = lambda request, found: (_ for _ in ()).throw(KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        world.run()
    assert world.store.request("fix", 9).state == st.R_NEW
    assert "**Findings.**" not in world.hub.said(9)
    daemon.explore_reply = usual
    world.daemon = world.start()  # the daemon starts again
    world.run()
    assert world.store.request("fix", 9).state == st.R_DONE
    assert len(world.agents.calls("explore")) == 1  # the agent was not run a second time
    assert world.hub.said(9).count("**Findings.**") == 1
    assert world.read("work/look-9/explore", "explore/a.txt") == "a\n"
    assert not daemon.explore_result(world.store.request("fix", 9)).exists()


def test_an_explorer_that_cannot_or_fails_is_reported(world):
    world.hub.file(9, "Look", FORM.format(what="Look.", kind="explore"))
    world.agents.tasks = {"explore": [{"outcome": "cannot", "summary": "Nothing to run."}]}
    world.run()
    assert world.store.request("fix", 9).state == st.R_STOPPED
    assert "cannot be explored here: Nothing to run." in world.hub.said(9)
    world.hub.file(10, "Look again", FORM.format(what="Look.", kind="explore"))
    world.agents.tasks = {"explore": [AgentResult("claude", "opus", failure="timeout",
                                                  summary="too long")] * 3}
    world.run()
    assert world.store.request("fix", 10).state == st.R_STOPPED
    assert "could not get past this after 3 tries" in world.hub.said(10)


# -- onboarding --------------------------------------------------------------------------

CODEOWNERS = "* @owner\n"


def proposal(contract: str, more: dict | None = None, notes=("`docs/` waits for review.",)):
    def script(kw):
        write({".factory/repo.yaml": contract, ".factory/Containerfile": "FROM scratch\n",
               "CODEOWNERS": CODEOWNERS, **(more or {})})(kw["worktree"])
        return {"outcome": "proposed", "summary": "Runs lint, the tests and the properties.",
                "notes": list(notes)}
    return script


@pytest.fixture
def bare(world) -> World:
    """The same world, whose trunk has no contract yet."""
    world.fx.commit("trunk", "trunk", {".factory/repo.yaml": None,
                                       ".factory/Containerfile": None}, "no contract")
    world.fx._git("checkout", "-q", "--detach", "trunk")
    return world


def test_a_repository_is_onboarded_by_one_pull_request(bare):
    world, said = bare, []
    digest = data.tree_digest(world.fx.data_root / "data" / "ref")
    world.agents.tasks = {"onboard": [
        proposal("version: 1\nchecks: []\n"),  # not a contract the factory can use
        proposal(science_contract(digest).replace('report: {build: "sh src/stats/report.sh", '
                                                  "output: reports/, rtol: 1e-6}\n", ""),
                 # The second two are what the agent's sandbox leaves, not changes.
                 {"src/calc/square.sh": "square() { echo 4; }\n", ".bashrc": "",
                  "package.json": ""})]}
    address = world.daemon.onboard(TARGET, say=said.append)
    assert address == "https://github.com/o/r/pull/100"
    assert world.hub.pulls[100] == ("work/owner-contract", "trunk")
    assert world.hub.titles[100] == "Factory contract for fix"
    first, second = world.agents.calls("onboard")
    assert first["model"] == "claude-opus-5-6" and "Edit" in first["tools"]
    assert f"`data/ref/`: 1 file(s), 8 bytes, sha256 `{digest}`" in first["prompt"]
    assert first["data"][0].target == "/work/data/ref"
    assert "## Your last attempt" in second["prompt"]
    assert "`.factory/repo.yaml`:" in second["prompt"]
    # Only the contract's files are proposed, whatever else the agent touched.
    assert world.read("work/owner-contract", "src/calc/square.sh") == \
        world.read("trunk", "src/calc/square.sh")
    assert world.read("work/owner-contract", "CODEOWNERS") == CODEOWNERS
    proposed = load_contract(world.read("work/owner-contract", ".factory/repo.yaml"))
    assert proposed.environment.data[0].sha256 == digest
    body = world.hub.bodies[100]
    assert "Runs lint, the tests and the properties." in body
    assert "- `docs/` waits for review." in body
    assert "tests          test      component  ok" in body and "holds what the contract" in body
    assert "They were left out: `src/calc/square.sh`." in body
    assert "factory doctor --target fix" in body and "Not clean" not in body
    assert any("healthy" in line for line in said)

    # Asking again does nothing once the trunk has a contract.
    world.fx._git("update-ref", "refs/heads/trunk",
                  world.fx.repo.commit("refs/heads/work/owner-contract"))
    said.clear()
    assert world.daemon.onboard(TARGET, say=said.append) is None
    assert "already has .factory/repo.yaml" in said[0]


def test_a_proposal_that_is_still_not_clean_says_so(bare):
    hollow = CONTRACT.replace(
        "protected:",
        '  - {id: smoke, kind: test, run: "true", covers: ["src/calc/**"], timeout: 30s}\n'
        "protected:")
    bare.agents.tasks = {"onboard": [proposal(hollow)] * 3}
    assert bare.daemon.onboard(TARGET, say=lambda text: None) is not None
    assert len(bare.agents.calls("onboard")) == 3
    assert "still passes when the files it `covers` are deleted" in \
        bare.agents.calls("onboard")[2]["prompt"]
    body = bare.hub.bodies[100]
    assert "**Not clean after 3 round(s).**" in body and "Check `smoke` still passes" in body
    assert "FLAGGED: still passes with its covered paths deleted" in body


def test_nothing_is_proposed_without_a_usable_contract_or_with_a_credential(bare):
    said = []
    bare.agents.tasks = {"onboard": [proposal("version: 1\nchecks: []\n")] * 3}
    assert bare.daemon.onboard(TARGET, say=said.append) is None
    assert not bare.hub.pulls and any("No usable contract" in line for line in said)
    bare.agents.tasks = {"onboard": [proposal(CONTRACT, notes=(f"I found {TOKEN}",))]}
    assert bare.daemon.onboard(TARGET, say=said.append) is None
    assert not bare.hub.pulls and "held a credential" in said[-1]
    bare.agents.tasks = {"onboard": [proposal(CONTRACT.replace("approvers: [owner]",
                                                               "approvers: [someone]"))] * 3}
    assert bare.daemon.onboard(TARGET, say=said.append) is not None
    assert "only the target's owners may approve" in bare.hub.bodies[100]


def test_data_directories_are_found_where_the_files_are(tmp_path):
    put_data(tmp_path)
    (tmp_path / "data" / "ref" / "deep").mkdir()
    (tmp_path / "data" / "ref" / "deep" / "x.bin").write_bytes(b"\0" * 10)
    (tmp_path / "tables").mkdir()
    (tmp_path / "tables" / "t.csv").write_text("a,b\n")
    (tmp_path / "empty").mkdir()
    found = find_data(tmp_path)
    assert [(d["path"], d["files"], d["bytes"]) for d in found] == \
        [("data/ref/", 2, 18), ("tables/", 1, 4)]
    assert found[0]["sha256"] == data.tree_digest(tmp_path / "data" / "ref")
    assert find_data(tmp_path / "absent") == []


# -- the audit archive -------------------------------------------------------------------


def test_an_archive_folder_holds_what_a_decision_rests_on_and_notices_a_change(tmp_path):
    log = tmp_path / "tests.log"
    log.write_text("4 passed\n")
    outcomes = [Outcome("tests", "test", "tree1", 0, 2.5, log=str(log)),
                Outcome("lint", "static", "tree1", 1, 0.5, tail="bad")]
    where = audit.folder(tmp_path, "fix", "sums", "acceptance", 12, "abcdef0123456789")
    assert where == tmp_path / "audit" / "fix" / "sums" / "acceptance-12-abcdef012345"
    manifest = audit.write(where, {"pr": 12, "head": "abcdef0123456789", "seed": "7"},
                           {"evidence.md": "# Evidence\n"}, outcomes)
    assert (where / "logs" / "01-tests.log").read_text() == "4 passed\n"
    assert manifest["checks"][0]["log"] == "logs/01-tests.log"
    assert manifest["checks"][1]["log"] is None and manifest["checks"][1]["passed"] is False
    assert json.loads((where / "manifest.json").read_text()) == manifest
    [(found, read)] = audit.entries(tmp_path, "fix")
    assert found == where and audit.verify(found, read) == []
    assert audit.entries(tmp_path, "fix", "other") == []
    (where / "logs" / "01-tests.log").write_text("5 passed\n")
    (where / "evidence.md").unlink()
    assert audit.verify(where, read) == ["logs/01-tests.log: changed since it was archived",
                                         "evidence.md: missing"]
    assert audit.folder(tmp_path, "fix", None, "owner change", 3, "f" * 40).parts[-2:] == \
        ("trunk", "owner-change-3-ffffffffffff")


def test_the_gate_archives_a_decision_for_a_repository_that_asks(lab, tmp_path, monkeypatch):
    fx = lab.fx
    traced = fx.commit("trunk", lab.trunk, {
        ".factory/repo.yaml": lab.contract + "audit_profile: traceability\n",
        "src/stats/report.sh": REPORT_SH, "reports/sums.md": GOOD_REPORT}, "traceability")
    gate = GateService.__new__(GateService)
    gate.config, gate.state, gate.mirror, gate.runners = TARGET, tmp_path / "state", fx.repo, []
    monkeypatch.setattr(audit, "image", lambda tag: {"tag": tag, "id": "sha256:feed"})
    assert gate.audited(traced) and not gate.audited(lab.trunk)

    log = tmp_path / "kept.log"
    log.write_text("ok\n")
    runner = SimpleNamespace(contract=load_contract(fx.repo.read(traced, ".factory/repo.yaml")),
                             trusted=traced, _image="localhost/factory-check:abc")
    gate.runners = [runner]
    verdict = evaluate_trunk(fx.repo, lab.trunk, traced, fx.runner_factory(), approved=True)
    assert verdict.state is State.GREEN, verdict.markdown()
    verdict.outcomes[0] = Outcome("lint", "static", verdict.outcomes[0].tree, 0, 0.1,
                                  log=str(log))
    pull = {"base": {"ref": "trunk"}}
    gate.archive(31, pull, Target(Kind.OWNER), verdict, traced, True, None, None)
    gate.archive(31, pull, Target(Kind.OWNER), verdict, traced, True, True, None)  # once merged
    [(where, manifest)] = audit.entries(gate.state, "fix")
    assert where.name == f"owner-change-31-{traced[:12]}" and audit.verify(where, manifest) == []
    assert manifest["merged"] is True and manifest["approved"] and manifest["seed"] == "12345"
    assert manifest["image"] == {"tag": "localhost/factory-check:abc", "id": "sha256:feed"}
    assert manifest["data"] == [{"path": "data/ref/", "sha256": lab.digest}]
    assert manifest["report"]["same"] and manifest["seed_env"] == "FACTORY_SEED"
    assert manifest["containerfile"] == fx.repo.entry_at(traced, ".factory/Containerfile")[1]
    assert [c["id"] for c in manifest["checks"]] == ["lint", "tests", "props", "report"]
    assert manifest["checks"][0]["log"] == "logs/01-lint.log" and manifest["tools"]["python"]
    assert "**Owner change**" in (where / "verdict.md").read_text()


# -- what leaves the machine ---------------------------------------------------------------

def test_nothing_sent_to_github_names_the_home_directory(monkeypatch):
    from factory import github

    sent = []

    class Answer:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b"{}"

    def urlopen(request, timeout=None):
        sent.append(json.loads(request.data))
        return Answer()

    monkeypatch.setattr(github.urllib.request, "urlopen", urlopen)
    home = str(Path.home())
    github.call("PATCH", "/repos/o/r/pulls/1", token="t", body={
        "body": f"kept under `{home}/.local/state/software-factory/audit/x`",
        "labels": [f"{home}/a", "plain"], "draft": False, "count": 3})
    assert sent == [{"body": "kept under `~/.local/state/software-factory/audit/x`",
                     "labels": ["~/a", "plain"], "draft": False, "count": 3}]
    assert home not in json.dumps(github.public({"deep": [{"er": f"at {home}"}]}))
