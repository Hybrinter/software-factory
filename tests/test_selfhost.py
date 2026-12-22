"""The factory as one of its own targets: its contract, its rulesets and its settings."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from factory import rulesets
from factory.config import DEFAULT_ROUTES, Route, check_independence, load_config
from factory.contract import load_contract

ROOT = Path(__file__).parent.parent
OWNER_ONLY = "this path always needs the owner"


def contract():
    return load_contract((ROOT / ".factory/repo.yaml").read_bytes())


def loaded_at_start(module: str) -> set[str]:
    """The factory's modules that `module` imports at its top level."""
    tree = ast.parse((ROOT / "src/factory" / f"{module}.py").read_text(encoding="utf-8"))
    names = set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "factory":
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("factory."):
            names.add(node.module.split(".")[1])
    return names


def imported_by(module: str, seen: set[str] | None = None) -> set[str]:
    """Every module of the factory that `module` loads, directly or through another,
    wherever in the file the import is written."""
    seen = set() if seen is None else seen
    if module in seen:
        return seen
    seen.add(module)
    tree = ast.parse((ROOT / "src/factory" / f"{module}.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.ImportFrom) and node.module == "factory":
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("factory."):
            names = [node.module.split(".")[1]]
        elif isinstance(node, ast.Import):
            names = [alias.name.split(".")[1] for alias in node.names
                     if alias.name.startswith("factory.")]
        for name in names:
            if (ROOT / "src/factory" / f"{name}.py").exists():
                imported_by(name, seen)
    return seen


def test_everything_the_gate_runs_waits_for_the_owner():
    """The gate decides merges. Its own code, and every module it loads, must never
    merge on the checks alone: a change there could weaken the checks that admit it."""
    rules = contract()
    # The daemon runs the gate as `python -m factory.cli gate`, so whatever the command
    # line loads at its start runs with the gate's identity too.
    kernel = set().union(*(imported_by(m) for m in ("service", "gate", "agents", "proxy")),
                         *(imported_by(m) for m in loaded_at_start("cli")), {"cli"})
    assert "reviewing" in kernel  # what the reviewer is told
    for module in sorted(kernel):
        assert rules.review_reason(f"src/factory/{module}.py") == OWNER_ONLY, module
    assert "daemon" not in kernel  # the gate does not depend on the code it judges for


def test_the_daemons_own_code_can_merge_on_the_checks():
    rules = contract()
    for module in ("daemon", "building", "sides", "store", "upkeep"):
        rule = rules.automerge_rule(f"src/factory/{module}.py")
        assert set(rule.needs) == {"static", "test", "property"}
        assert rules.review_reason(f"src/factory/{module}.py") is None  # `props` covers it
    for path in ("src/factory/pipeline.py", "src/factory/prompts.py", "src/factory/report.py",
                 "src/factory/a_new_module.py", "tests/test_new.py", "docs/guide.md",
                 "README.md"):
        assert rules.review_reason(path) is None, path
    assert rules.review_reason("scripts/anything.sh") == "no automerge rule matches this path"


def test_what_defines_the_checks_or_runs_with_the_owners_access_is_protected():
    rules = contract()
    for path in (".factory/repo.yaml", ".factory/Containerfile", "pyproject.toml", "uv.lock",
                 "factory.yaml", "CODEOWNERS", ".github/ISSUE_TEMPLATE/factory-request.yml",
                 "ops/phase4/install.sh", "tools/mutate.py", "docs/council/design.md",
                 "tests/conftest.py", "tests/properties/conftest.py",
                 "tests/acceptance/test_x.py", "specs/x/plan.yaml", "CLAUDE.md"):
        assert rules.is_protected(path), path
    for path in ("src/factory/daemon.py", "tests/test_daemon.py", "docs/guide.md"):
        assert not rules.is_protected(path), path


def test_the_checks_are_the_ones_the_contract_names():
    rules = contract()
    stages = {check.id: (check.kind, check.stage) for check in rules.checks}
    assert stages == {"lint": ("static", "component"), "tests": ("test", "component"),
                      "props": ("property", "component"), "crash": ("test", "nightly"),
                      "mutation": ("mutation", "nightly")}
    assert rules.environment.seed_env == "FACTORY_SEED"
    assert "$FACTORY_SEED" in rules.check("props").run
    for check in rules.checks:  # every file a check names exists
        for word in check.run.replace("'", " ").split():
            if word.startswith(("tests/", "tools/", "src/")):
                assert (ROOT / word.split("::")[0]).exists(), word
    for pattern in rules.check("props").covers:
        assert (ROOT / pattern).exists(), pattern


def test_the_factory_is_a_target_with_its_own_trunk_and_rulesets():
    config = load_config(ROOT / "factory.yaml")
    target = config.target("factory")
    assert (target.trunk, target.feature_prefix, target.work_prefix) == \
        ("main", "feature/", "work/")
    assert target.feature_branch("x") == "feature/x"
    # No branch of one target can be taken for a branch of another in the same repository.
    for other in config.targets.values():
        if other.name != "factory" and other.repo.lower() == target.repo.lower():
            assert target.slug_of(other.trunk) is None and other.slug_of("main") is None
            assert target.slug_of(other.feature_branch("x")) is None
    feature, trunk = rulesets.definitions(target, 42)
    assert (feature["name"], trunk["name"]) == ("factory-feature", "factory-trunk")
    assert trunk["conditions"]["ref_name"]["include"] == ["refs/heads/main"]
    assert feature["conditions"]["ref_name"]["include"] == ["refs/heads/feature/**"]
    assert not trunk["bypass_actors"] and trunk["enforcement"] == "active"
    review = next(r for r in trunk["rules"] if r["type"] == "pull_request")["parameters"]
    assert review["require_code_owner_review"] and review["require_last_push_approval"]
    assert review["required_approving_review_count"] == 1
    required = next(r for r in trunk["rules"] if r["type"] == "required_status_checks")
    assert required["parameters"]["required_status_checks"] == \
        [{"context": "factory/gate", "integration_id": 42}]
    assert (ROOT / "CODEOWNERS").read_text().split() == ["*", f"@{target.owners[0]}"]


def test_the_routes_and_the_unattended_settings_are_read():
    config = load_config(ROOT / "factory.yaml")
    assert {route.harness for route in config.routes.values()} == {"claude", "agy"}
    # The Pro plan does not include Fable.
    assert not any("fable" in model for route in config.routes.values()
                   for model in route.models)
    # The owner's choice: no Carbon, and nothing older than Claude 5.6. A short name such
    # as `sonnet` means whatever the installed Claude Code says, which is Sonnet 5.5.
    names = {(route.harness, model) for route in config.routes.values() for model in route.models}
    assert not any("carbon" in model for _harness, model in names)
    assert all(model.startswith(("claude-opus-5-6", "claude-sonnet-5-6"))
               for harness, model in names if harness == "claude")
    assert 0 <= config.nightly_hour < 24 and config.report_label == "factory-report"


def test_the_table_in_the_file_and_the_built_in_one_are_the_same():
    assert load_config(ROOT / "factory.yaml").routes == DEFAULT_ROUTES


@pytest.mark.parametrize("changes, told", [
    ({"review.agy": Route("agy", ("gemini-4-neon-high",))}, "cannot write its checks or review"),
    ({"acceptance": Route("claude", ("claude-opus-5-6",))}, "cannot write its checks or review"),
    ({"build.routine": Route("agy", ("gemini-helium-high",)),
      "review.agy": Route("agy", ("gemini-4-neon-high",))}, "build.routine and review.agy"),
    ({"translate.agy": Route("claude", ("claude-opus-5-6",))}, "translate.agy must be"),
    ({"build.core": Route("agy", ("claude-opus-5-5-high",))}, "is not a Gemini model"),
    ({"council": Route("claude", ("claude-opus-5-6",))}, "council and plan are the same vendor"),
    ({"build.core": Route("codex", ("gpt",))}, "unknown harness"),
], ids=["review", "checks", "moved-class", "reader", "claude-through-agy", "council",
        "harness"])
def test_a_table_in_which_a_vendor_judges_itself_is_refused(changes, told):
    check_independence(DEFAULT_ROUTES)
    with pytest.raises(ValueError, match=told):
        check_independence({**DEFAULT_ROUTES, **changes})
