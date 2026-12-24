import pytest

from conftest import A1_CHECK, CONTRACT, plan_yaml
from factory.contract import ContractError, load_contract, parse_duration
from factory.globs import GlobError, compile_glob, matches
from factory.plan import PlanError, classes_of, load_plan


@pytest.mark.parametrize("pattern, path, expected", [
    ("src/**", "src/a.py", True),
    ("src/**", "src/a/b/c.py", True),
    ("src/**", "src", False),
    ("src/**", "srcx/a.py", False),
    ("**/conftest.py", "conftest.py", True),
    ("**/conftest.py", "tests/unit/conftest.py", True),
    ("**/conftest.py", "tests/unit/conftest.pyc", False),
    ("**/.claude/**", ".claude/settings.json", True),
    ("**/.claude/**", "src/pkg/.claude/hooks/x.sh", True),
    ("src/*/", "src/solver/core.py", True),
    ("src/*/", "src/top.py", False),
    ("pyproject.toml", "pyproject.toml", True),
    ("pyproject.toml", "sub/pyproject.toml", False),
    ("src/*.py", "src/a.py", True),
    ("src/*.py", "src/a/b.py", False),
    ("docs/?.md", "docs/a.md", True),
    ("src/[ab].py", "src/a.py", False),  # no character classes: brackets are literal
    ("**", "anything/at/all", True),
])
def test_glob(pattern, path, expected):
    assert matches(path, pattern) is expected


@pytest.mark.parametrize("pattern", ["", "/abs", "a//b", "a/../b", "a/**b"])
def test_glob_rejects(pattern):
    with pytest.raises(GlobError):
        compile_glob(pattern)


def test_duration():
    assert (parse_duration("90s"), parse_duration("15m"), parse_duration("3h")) == (90, 900, 10800)
    assert parse_duration(45) == 45
    with pytest.raises(ValueError):
        parse_duration("soon")


def test_contract_loads():
    contract = load_contract(CONTRACT)
    assert [c.id for c in contract.component_checks()] == ["lint", "tests", "props"]
    assert contract.check("lint").covers == ("**",)  # the default for a static check
    assert contract.kinds_covering("src/calc/a.sh") == {"static", "test", "property"}
    assert contract.kinds_covering("src/other/a.sh") == {"static", "test"}
    assert contract.kinds_covering("src/calc/a.sh", frozenset({"props"})) == {"static", "test"}


def test_the_optional_formatter_and_changed_list():
    contract = load_contract(CONTRACT)
    assert contract.format is None and contract.environment.changed_env is None
    seed = "  seed_env: FACTORY_SEED\n"
    contract = load_contract(CONTRACT.replace(seed, seed + "  changed_env: CHANGED\n")
                             + 'format: "tidy ."\n')
    assert (contract.format, contract.environment.changed_env) == ("tidy .", "CHANGED")
    with pytest.raises(ContractError) as err:
        load_contract(CONTRACT.replace(seed, seed + "  changed_env: FACTORY_SEED\n")
                      + 'format: " "\n')
    assert "same variable as seed_env" in str(err.value) and "format: must not" in str(err.value)


def test_review_reasons():
    contract = load_contract(CONTRACT)
    assert contract.review_reason("src/calc/a.sh") is None
    assert contract.review_reason("tests/unit/t.sh") is None
    assert "always needs the owner" in contract.review_reason("src/io/schema.sh")
    assert "no automerge rule" in contract.review_reason("docs/x.md")
    # A flagged check counts for nothing.
    assert "property" in contract.review_reason("src/calc/a.sh", frozenset({"props"}))


@pytest.mark.parametrize("path", [
    ".factory/repo.yaml", ".github/workflows/ci.yml", "CODEOWNERS", "specs/x/plan.yaml",
    ".claude/settings.json", "src/calc/.claude/hooks/a.sh", "src/calc/CLAUDE.md",
    "src/calc/claude.md", "pkg/.MCP.json", "AGENTS.md", "a/b/GEMINI.md", ".agents/x",
    "x/_agent/y", ".gemini/config.json", "tools/run.sh", "requirements.lock",
    "tests/acceptance/test_a1.sh",
])
def test_protected(path):
    assert load_contract(CONTRACT).is_protected(path)


@pytest.mark.parametrize("path", ["src/calc/a.sh", "tests/unit/t.sh", "docs/claude.md.txt",
                                  "src/agents/x.py", "sub/requirements.lock"])
def test_not_protected(path):
    assert not load_contract(CONTRACT).is_protected(path)


def test_contract_reports_every_problem():
    bad = """
version: 2
environment: {}
checks:
  - {id: Tests, kind: unit, run: "x", status: "y", stage: sometimes}
  - {id: props, kind: property, run: "x"}
  - {id: props, kind: static, timeout: "soon"}
forbid_added: ["("]
automerge: [{paths: ["a/../b"], needs: [magic]}]
approvers: []
surprise: 1
"""
    with pytest.raises(ContractError) as err:
        load_contract(bad)
    text = str(err.value)
    for expected in ["version", "containerfile", "kind must be", "exactly one of", "stage must be",
                     "must state 'covers'", "duplicate id", "not a duration",
                     "regular expression", "unknown magic", "approvers", "unknown key 'surprise'",
                     "'..' segment"]:
        assert expected in text, expected


def test_plan_loads():
    contract = load_contract(CONTRACT)
    plan = load_plan(plan_yaml({"A1": A1_CHECK}), "cube", contract)
    assert plan.component("cube").rows == ("A1",)
    assert [a.final for a in plan.promoted_by("cube")] == ["tests/acceptance/test_a1.sh"]
    assert plan.may_change_test("tests/unit/test_square.sh")
    assert not plan.may_change_test("tests/unit/test_misc.sh")


def test_plan_problems():
    contract = load_contract(CONTRACT)
    bad = """
version: 1
slug: other
components:
  - {name: cube, paths: ["src/**"], rows: [A1, A9]}
  - {name: idle, paths: ["docs/**"]}
acceptance:
  - {row: A1, staged: tests/a.sh, sha256: abc, final: specs/x, component: nobody, check: lint}
"""
    with pytest.raises(PlanError) as err:
        load_plan(bad, "cube", contract)
    text = str(err.value)
    for expected in ["lives under specs/cube", "staged: must be", "not a SHA-256",
                     "unknown component", "not a valid destination", "static check may not judge",
                     "unknown row 'A9'", "owns no acceptance row"]:
        assert expected in text, expected


# -- routing class ------------------------------------------------------------------


def test_component_class_follows_the_rows_unless_the_planner_says():
    contract = load_contract(CONTRACT)
    text = plan_yaml({"A1": A1_CHECK})
    assert load_plan(text, "cube", contract).component_class("cube", contract) == "routine"
    numeric = text.replace("{row: A1,", "{row: A1, kind: tolerance,")
    assert load_plan(numeric, "cube", contract).component_class("cube", contract) == "core"
    marked = text.replace("{name: cube,", "{name: cube, class: core,")
    assert load_plan(marked, "cube", contract).component_class("cube", contract) == "core"
    with pytest.raises(PlanError, match="routine or core"):
        load_plan(text.replace("{name: cube,", "{name: cube, class: vital,"), "cube", contract)


def test_one_core_component_makes_a_small_feature_core_and_leaves_a_large_one_mixed():
    contract = load_contract(CONTRACT)
    rows = [("a", "tolerance", "tests"), ("b", "exact", "tests")]
    three = dict.fromkeys(["a", "b", "c"])
    assert classes_of(three, rows, contract) == dict.fromkeys(three, "core")
    assert classes_of(three, rows[1:], contract) == dict.fromkeys(three, "routine")
    assert classes_of({**three, "d": None}, rows, contract) == {
        "a": "core", "b": "routine", "c": "routine", "d": "routine"}


def test_red_run_parsing_validation_and_for_red():
    with_red = CONTRACT.replace(
        "checks:\n",
        "checks:\n  - {id: fast, kind: test, run: 'pytest -q', "
        "red_run: 'pytest -x -q', covers: ['src/**'], timeout: 5m}\n",
    )
    contract = load_contract(with_red)
    fast = contract.check("fast")
    assert fast.red_run == "pytest -x -q"
    assert fast.for_red().run == "pytest -x -q"
    assert fast.run == "pytest -q"

    plain = contract.check("tests")
    assert plain.red_run is None and plain.for_red() == plain

    with pytest.raises(ContractError, match="red_run"):
        load_contract(CONTRACT.replace(
            "checks:\n",
            "checks:\n  - {id: b1, kind: test, run: x, red_run: 123, "
            "covers: ['src/**'], timeout: 5m}\n",
        ))
    with pytest.raises(ContractError, match="red_run"):
        load_contract(CONTRACT.replace(
            "checks:\n",
            "checks:\n  - {id: b2, kind: test, run: x, red_run: '   ', "
            "covers: ['src/**'], timeout: 5m}\n",
        ))
