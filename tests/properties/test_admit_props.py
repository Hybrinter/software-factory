"""What the gate copies from a pull request into the tree it checks. Whatever a builder's
component claims as its paths, an unapproved change must never reach the files that
define the checks or configure the agents."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from factory.contract import load_contract
from factory.gate import read_contract, read_plan
from factory.git import Entry
from factory.globs import matches_any
from factory.plan import Component, Plan
from factory.treebuilder import admit, build

CONTRACT = load_contract(b"""\
version: 1
environment: {containerfile: .factory/Containerfile}
checks:
  - {id: tests, kind: test, run: "true", covers: ["src/**"]}
protected: ["tests/acceptance/**", "pyproject.toml", "tools/**"]
tests: ["tests/**"]
automerge:
  - {paths: ["src/**"], needs: [test]}
approvers: [owner]
""")

AGENT_DIRS = {".claude", ".agents", ".agent", "_agents", "_agent"}
AGENT_FILES = {"claude.md", "claude.local.md", "agents.md", "gemini.md", ".mcp.json"}
WORDS = ["src", "tests", "acceptance", "unit", "tools", "docs", "specs", ".factory", ".github",
         ".gemini", ".claude", ".agents", "_agent", "CLAUDE.md", "AGENTS.md", "GEMINI.md",
         ".mcp.json", "CODEOWNERS", "pyproject.toml", "a.py", "test_a.py", "repo.yaml"]


def spelling(word: str):
    return st.sampled_from([word, word.upper(), word.lower(), word.title()])


NAME = st.sampled_from(WORDS).flatmap(spelling)
PATH = st.lists(NAME, min_size=1, max_size=4).map("/".join)
CLAIM = st.lists(st.one_of(st.just("**"), st.just("*"), NAME), min_size=1, max_size=4).map(
    "/".join)
MODE = st.sampled_from(["100644", "100755", "120000", "160000"])
STATUS = st.sampled_from(["A", "M", "D", "T"])


def defines_checks_or_agents(path: str) -> bool:
    """Written without the contract's own patterns: what must never change unreviewed."""
    lower = path.lower()
    names = lower.split("/")
    return (names[0] in (".factory", ".github", "specs", ".gemini") and len(names) > 1
            or lower in ("codeowners", "docs/codeowners")
            or any(name in AGENT_DIRS for name in names[:-1])
            or names[-1] in AGENT_FILES
            or path in ("pyproject.toml",)
            or path.startswith(("tests/acceptance/", "tools/")) and len(names) > 1)


def plan_for(claims: list[str], changed_tests: list[str]) -> tuple[Plan, Component]:
    component = Component("c", tuple(claims), (), ())
    return Plan("s", "feature", (component,), (), tuple(changed_tests), None), component


@given(PATH, st.lists(CLAIM, min_size=1, max_size=3), st.lists(CLAIM, max_size=2), STATUS, MODE)
def test_no_claim_lets_an_unapproved_change_reach_checks_or_agent_files(
        path, claims, changed_tests, status, mode):
    plan, component = plan_for(claims, changed_tests)
    entry = Entry(status, "100644", mode, "0" * 40, "1" * 40, path)
    reason = admit(entry, CONTRACT, plan, component, frozenset(), approved=False)
    if defines_checks_or_agents(path):
        assert reason is not None, f"{path} was admitted for a component claiming {claims}"
    if reason is None:
        assert status == "D" or mode in ("100644", "100755")  # regular files only


@given(PATH, st.lists(CLAIM, min_size=1, max_size=3), STATUS)
def test_outside_its_claim_a_component_may_only_add_tests(path, claims, status):
    plan, component = plan_for(claims, [])
    entry = Entry(status, "100644", "100644", "0" * 40, "1" * 40, path)
    if admit(entry, CONTRACT, plan, component, frozenset(), approved=False) is None:
        inside = matches_any(path, claims)
        new_test = CONTRACT.is_test(path) and status == "A"
        assert inside or new_test, f"{status} {path} admitted outside {claims}"


@given(PATH, STATUS)
def test_a_final_acceptance_path_of_any_plan_is_closed_to_every_component(path, status):
    plan, component = plan_for(["**"], ["**"])
    entry = Entry(status, "100644", "100644", "0" * 40, "1" * 40, path)
    assert admit(entry, CONTRACT, plan, component, frozenset({path}), approved=False) is not None


def test_a_tree_is_built_as_unapproved_unless_the_caller_says_otherwise(fx):
    """Not a property: the one place a default decides, on a real repository."""
    head = fx.component_pr({"tools/run.sh": "exit 0\n"})  # a protected file, and the code
    contract = read_contract(fx.repo, fx.feature)
    plan = read_plan(fx.repo, fx.feature, "cube", contract)
    component = plan.component("cube")
    result = build(fx.repo, fx.feature, head, contract, plan, component, frozenset())
    assert not result.equal
    assert [(r.path, r.reason.split(";")[0]) for r in result.rejected] == \
        [("tools/run.sh", "protected file")]
    assert [m.path for m in result.mismatched] == ["tools/run.sh"]
    assert "src/calc/cube.sh" in [entry.path for entry in result.applied]
    approved = build(fx.repo, fx.feature, head, contract, plan, component, frozenset(),
                     approved=True)
    assert approved.equal and not approved.rejected
