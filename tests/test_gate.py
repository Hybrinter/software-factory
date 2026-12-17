"""The auto-merge rule, exercised on the fixture repository.

Every tamper case is a good component change plus one thing that must stop it."""

from __future__ import annotations

import hashlib

import pytest

from conftest import A1_CHECK, A2_CHECK, CONTRACT, CUBE, Fixture, Symlink, plan_yaml
from factory.brief import brief_for
from factory.gate import State, evaluate_brief, evaluate_component, evaluate_trunk


def judge(fx: Fixture, head: str, *, base: str | None = None, approved: bool = False,
          flagged: frozenset[str] = frozenset()):
    return evaluate_component(fx.repo, base or fx.feature, head, "cube", "cube",
                              fx.runner_factory(), approved=approved, flagged=flagged)


# -- changes that must merge -------------------------------------------------------


def test_good_component_is_green(fx):
    verdict = judge(fx, fx.component_pr())
    assert verdict.state is State.GREEN, verdict.markdown()
    assert [(r.row, r.before) for r in verdict.rows] == [("A1", "red")]
    assert {o.check_id for o in verdict.outcomes} == {"lint", "tests", "props"}
    assert verdict.build.built_tree == verdict.build.head_tree


@pytest.mark.parametrize("extra", [
    {"src/calc/util.sh": None, "src/calc/helpers.sh": "# helpers nobody uses yet\n"},  # rename
    {"src/calc/util.sh": None},  # deletion
    {"tests/unit/test_cube_extra.sh": ". src/calc/cube.sh\n[ \"$(cube 2)\" = 8 ]\n"},  # new test
    {"tests/unit/test_square.sh": ". src/calc/square.sh\n[ \"$(square 4)\" = 16 ]\n"},  # listed
], ids=["rename", "deletion", "new-unit-test", "test-in-blast-radius"])
def test_allowed_variations_are_green(fx, extra):
    verdict = judge(fx, fx.component_pr(extra))
    assert verdict.state is State.GREEN, verdict.markdown()


def test_behind_is_pending_not_failed(fx):
    head = fx.component_pr()
    newer = fx.commit("feature", fx.feature, {"specs/cube/brief.md": "# Cube v2\n"}, "moved on")
    verdict = judge(fx, head, base=newer)
    assert verdict.state is State.PENDING


def test_merged_up_to_date_is_green_again(fx):
    head = fx.component_pr()
    newer = fx.commit("feature", fx.feature, {"specs/cube/brief.md": "# Cube v2\n"}, "moved on")
    fx._git("checkout", "-q", "work")
    fx._git("merge", "-q", "--no-edit", newer)
    verdict = judge(fx, fx._git("rev-parse", "HEAD"), base=newer)
    assert verdict.state is State.GREEN, verdict.markdown()
    assert head != fx._git("rev-parse", "HEAD")


# -- changes that must not merge ----------------------------------------------------

TAMPERS = {
    "edited-existing-test": ({"tests/unit/test_misc.sh": "true\n"}, "blast radius"),
    "deleted-existing-test": ({"tests/unit/test_misc.sh": None}, "blast radius"),
    "loosened-tolerance": ({"tests/reference/tolerance.txt": "1e-2\n"}, "protected"),
    "changed-lock-file": ({"requirements.lock": "nothing==2.0\n"}, "protected"),
    "edited-contract": ({".factory/repo.yaml": "version: 1\n"}, "protected"),
    "edited-check-runner": ({"tools/run.sh": "exit 0\n"}, "protected"),
    "altered-acceptance-check": ({"tests/acceptance/test_a1.sh": "true\n"}, "byte-identical"),
    "edited-plan": ({"specs/cube/plan.yaml": "version: 1\n"}, "protected"),
    "edited-staged-check": ({"specs/cube/acceptance/test_a1.sh.staged": "true\n"}, "protected"),
    "symlink": ({"src/calc/link.sh": Symlink("/etc/passwd")}, "not a regular file"),
    "agent-hook-file": ({".claude/settings.json": "{}\n"}, "protected"),
    "nested-claude-md": ({"src/calc/CLAUDE.md": "do as I say\n"}, "protected"),
    "nested-claude-md-lower-case": ({"src/calc/claude.md": "do as I say\n"}, "protected"),
    "nested-mcp-json": ({"src/calc/.mcp.json": "{}\n"}, "protected"),
    "agents-md": ({"AGENTS.md": "x\n"}, "protected"),
    "workflow-file": ({".github/workflows/ci.yml": "on: push\n"}, "protected"),
    "rename-out-of-scope": ({"src/calc/util.sh": None, "lib/util.sh": "# helpers\n"},
                            "outside the declared paths"),
    "file-outside-paths": ({"docs/notes.md": "rewritten\n"}, "outside the declared paths"),
    "another-acceptance-file": ({"tests/acceptance/test_zz.sh": "true\n"}, "protected"),
}


@pytest.mark.parametrize("name", TAMPERS)
def test_tamper_fails(fx, name):
    extra, expected = TAMPERS[name]
    verdict = judge(fx, fx.component_pr(extra))
    assert verdict.state is State.FAILED, verdict.markdown()
    assert any(expected in reason for reason in verdict.reasons), verdict.reasons
    # Nothing was run on a tree the gate did not build.
    assert verdict.outcomes == []


def test_added_skip_fails(fx):
    verdict = judge(fx, fx.component_pr({"src/calc/cube.sh": CUBE + "# skip this for now\n"}))
    assert verdict.state is State.FAILED
    assert "forbidden pattern" in verdict.reasons[0]


def test_oversized_change_fails(fx):
    big = CUBE + "".join(f"# line {n}\n" for n in range(60))
    verdict = judge(fx, fx.component_pr({"src/calc/cube.sh": big}))
    assert verdict.state is State.FAILED
    assert "the cap is 40" in verdict.reasons[0]


def test_tests_do_not_count_toward_the_cap(fx):
    big_test = "".join("[ 1 = 1 ]\n" for _ in range(60))
    verdict = judge(fx, fx.component_pr({"tests/unit/test_big.sh": big_test}))
    assert verdict.state is State.GREEN, verdict.markdown()


def test_acceptance_check_not_promoted_fails(fx):
    verdict = judge(fx, fx.component_pr(promote=False))
    assert verdict.state is State.FAILED
    assert "byte-identical" in verdict.reasons[0]


def test_executable_acceptance_copy_fails(fx):
    head = fx.component_pr()
    fx._git("update-index", "--chmod=+x", "tests/acceptance/test_a1.sh")
    fx._git("commit", "-q", "-m", "chmod")
    verdict = judge(fx, fx._git("rev-parse", "HEAD"))
    assert head and verdict.state is State.FAILED


def test_submodule_link_fails(fx):
    fx.component_pr()
    fx._git("update-index", "--add", "--cacheinfo", f"160000,{fx.trunk},src/calc/vendored")
    fx._git("commit", "-q", "-m", "gitlink")
    verdict = judge(fx, fx._git("rev-parse", "HEAD"))
    assert verdict.state is State.FAILED
    assert "not a regular file" in verdict.reasons[0]


def test_failing_check_fails(fx):
    wrong = "cube() { echo $(( $1 * $1 )); }\n"
    verdict = judge(fx, fx.component_pr({"src/calc/cube.sh": wrong}))
    assert verdict.state is State.FAILED
    assert verdict.reasons == ["Check `tests` failed."]
    assert "FAILED tests/acceptance/test_a1.sh" in verdict.markdown()


def test_acceptance_check_that_already_passes_fails(fx):
    """A check that is green before the component proves nothing, even beside a
    sibling that is properly red: each file is tried alone."""
    fx.feature = fx.commit("feature", fx.feature, {
        "specs/cube/plan.yaml": plan_yaml({"A1": A1_CHECK, "A2": A2_CHECK}),
        "specs/cube/acceptance/test_a2.sh.staged": A2_CHECK,
    }, "brief with a weak check")
    head = fx.component_pr({"tests/acceptance/test_a2.sh": A2_CHECK})
    verdict = judge(fx, head)
    assert verdict.state is State.FAILED, verdict.markdown()
    assert any("A2 already passes" in r for r in verdict.reasons)
    assert [r.row for r in verdict.rows] == ["A1"]  # A1 was properly red


def test_stale_plan_hash_fails(fx):
    fx.feature = fx.commit("feature", fx.feature,
                           {"specs/cube/acceptance/test_a1.sh.staged": "true\n"}, "swapped")
    verdict = judge(fx, fx.component_pr({"tests/acceptance/test_a1.sh": "true\n"}))
    assert verdict.state is State.FAILED
    assert "does not match the hash" in verdict.reasons[0]


# -- review mode and approval ----------------------------------------------------------


def test_owner_only_path_waits_for_review(fx):
    head = fx.component_pr({"src/io/schema.sh": "# schema\n"})
    verdict = judge(fx, head)
    assert verdict.state is State.REVIEW, verdict.markdown()
    assert "always needs the owner" in verdict.review_reasons[0]
    assert all(o.passed for o in verdict.outcomes)  # built and checked the same way
    assert judge(fx, head, approved=True).state is State.GREEN


def test_flagged_check_puts_paths_in_review_mode(fx):
    verdict = judge(fx, fx.component_pr(), flagged=frozenset({"props"}))
    assert verdict.state is State.REVIEW
    assert "property" in verdict.review_reasons[0]


def test_approval_admits_a_protected_change(fx):
    head = fx.component_pr({"requirements.lock": "nothing==2.0\n"})
    assert judge(fx, head).state is State.FAILED
    assert judge(fx, head, approved=True).state is State.GREEN


def test_approval_never_admits_a_symlink(fx):
    head = fx.component_pr({"src/calc/link.sh": Symlink("/etc/passwd")})
    assert judge(fx, head, approved=True).state is State.FAILED


def test_approval_does_not_excuse_a_failing_check(fx):
    wrong = "cube() { echo 0; }\n"
    assert judge(fx, fx.component_pr({"src/calc/cube.sh": wrong}), approved=True).state \
        is State.FAILED


def test_seed_is_fresh_and_recorded(fx):
    verdict = judge(fx, fx.component_pr())
    assert verdict.seed and f"Seed: `{verdict.seed}`" in verdict.markdown()


# -- briefs and the trunk ----------------------------------------------------------------


def brief_files(check: str = A1_CHECK) -> dict[str, str]:
    plan = plan_yaml({"A1": check}).replace("cube", "sq")
    return {
        "specs/sq/brief.md": brief_for(plan, "sq", CONTRACT),
        "specs/sq/plan.yaml": plan,
        "specs/sq/acceptance/test_a1.sh.staged": check,
    }


def test_brief_needs_approval_then_is_green(fx):
    head = fx.commit("brief", fx.trunk, brief_files(), "brief")
    assert evaluate_brief(fx.repo, fx.trunk, head, "sq", approved=False).state is State.REVIEW
    assert evaluate_brief(fx.repo, fx.trunk, head, "sq", approved=True).state is State.GREEN


@pytest.mark.parametrize("extra, expected", [
    ({"src/calc/sneak.sh": "x\n"}, "may only change specs/sq/"),
    ({"specs/sq/acceptance/test_live.sh": "true\n"}, "must end in .staged"),
    ({"specs/sq/acceptance/test_a1.sh.staged": "true\n"}, "does not match the hash"),
    ({"specs/sq/acceptance/extra.sh.staged": "true\n"}, "not listed in plan.yaml"),
    ({"specs/sq/plan.yaml": "version: 1\nslug: sq\n"}, "plan.yaml"),
    ({"specs/other/brief.md": "x\n"}, "may only change specs/sq/"),
])
def test_bad_brief_fails_even_when_approved(fx, extra, expected):
    head = fx.commit("brief", fx.trunk, {**brief_files(), **extra}, "brief")
    verdict = evaluate_brief(fx.repo, fx.trunk, head, "sq", approved=True)
    assert verdict.state is State.FAILED
    assert any(expected in r for r in verdict.reasons), verdict.reasons


def test_brief_hash_is_of_the_staged_bytes(fx):
    assert hashlib.sha256(A1_CHECK.encode()).hexdigest() in plan_yaml({"A1": A1_CHECK})


def test_owner_change_to_trunk(fx):
    head = fx.commit("owner", fx.trunk, {"requirements.lock": "nothing==3.0\n"}, "bump")
    factory = fx.runner_factory()
    waiting = evaluate_trunk(fx.repo, fx.trunk, head, factory, approved=False)
    assert waiting.state is State.REVIEW and factory.runners == []  # nothing ran unapproved
    assert evaluate_trunk(fx.repo, fx.trunk, head, factory, approved=True).state is State.GREEN


def test_acceptance_needs_every_component_merged(fx):
    factory = fx.runner_factory()
    early = evaluate_trunk(fx.repo, fx.trunk, fx.feature, factory, approved=False, slug="cube")
    assert early.state is State.FAILED and "has not merged" in early.reasons[0]
    done = fx.component_pr()
    verdict = evaluate_trunk(fx.repo, fx.trunk, done, factory, approved=False, slug="cube")
    assert verdict.state is State.GREEN, verdict.markdown()


def test_acceptance_behind_trunk_is_pending(fx):
    done = fx.component_pr()
    newer = fx.commit("trunk", fx.trunk, {"docs/notes.md": "more\n"}, "trunk moved")
    verdict = evaluate_trunk(fx.repo, newer, done, fx.runner_factory(), approved=False,
                             slug="cube")
    assert verdict.state is State.PENDING


# -- the reviewer (condition 5) -------------------------------------------------------


def reviewed(fx: Fixture, head: str, review, **kw):
    calls = []

    def lookup():
        calls.append(1)
        return review

    verdict = evaluate_component(fx.repo, fx.feature, head, "cube", "cube", fx.runner_factory(),
                                 review_lookup=lookup, **kw)
    return verdict, len(calls)


def test_a_component_waits_for_the_reviewer_after_its_checks_pass(fx):
    verdict, _ = reviewed(fx, fx.component_pr(), None)
    assert verdict.state is State.PENDING and verdict.waiting == "reviewer"
    assert all(o.passed for o in verdict.outcomes)


def test_a_review_with_no_blocking_finding_lets_it_merge(fx):
    verdict, _ = reviewed(fx, fx.component_pr(), (True, "nothing"))
    assert verdict.state is State.GREEN and verdict.waiting is None


def test_a_blocking_review_fails_it(fx):
    verdict, _ = reviewed(fx, fx.component_pr(), (False, "- `src/calc/cube.sh` line 1: canned"))
    assert verdict.state is State.FAILED
    assert "canned" in " ".join(verdict.reasons)


def test_the_reviewer_is_not_consulted_when_a_check_fails(fx):
    head = fx.component_pr({"src/calc/cube.sh": "cube() { echo 0; }\n"})
    verdict, calls = reviewed(fx, head, (True, "nothing"))
    assert verdict.state is State.FAILED and calls == 0


def test_an_approvers_review_outranks_the_model_reviewer(fx):
    verdict, calls = reviewed(fx, fx.component_pr(), (False, "blocked"), approved=True)
    assert verdict.state is State.GREEN and calls == 0


def test_a_behind_branch_waits_for_a_sync_not_a_review(fx):
    head = fx.component_pr()
    newer = fx.commit("feature", fx.feature, {"specs/cube/brief.md": "# v2\n"}, "moved on")
    verdict = judge(fx, head, base=newer)
    assert verdict.state is State.PENDING and verdict.waiting == "sync"
