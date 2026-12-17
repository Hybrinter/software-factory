from __future__ import annotations

import pytest

from conftest import CONTRACT
from factory import scaffold
from factory.config import RepoConfig
from factory.contract import load_contract
from factory.doctor import audit
from factory.service import Kind, classify


def run_audit(fx, ref):
    return audit(fx.repo, ref, fx.runner_factory())


def test_healthy_repository(fx):
    report = run_audit(fx, fx.trunk)
    assert report.healthy, report.text()
    assert [(c.check_id, c.passes, c.hollow) for c in report.checks] == [
        ("lint", True, None), ("tests", True, False), ("props", True, False)]
    # docs/ matches no automerge rule, so it waits for review.
    assert report.review["no automerge rule matches this path"] >= 1
    assert any("tests/**" in rule for rule in report.weak_rules)


def test_flags_a_check_that_passes_with_its_covered_paths_deleted(fx):
    hollow = CONTRACT.replace(
        "protected:",
        '  - {id: smoke, kind: test, run: "true", covers: ["src/calc/**"], timeout: 30s}\n'
        "protected:")
    head = fx.commit("hollow", fx.trunk, {".factory/repo.yaml": hollow})
    report = run_audit(fx, head)
    assert report.flagged == ["smoke"]
    assert "still passes with its covered paths deleted" in report.text()
    assert not report.healthy


def test_flags_a_check_that_fails_on_the_trusted_branch(fx):
    head = fx.commit("broken", fx.trunk, {"src/calc/square.sh": "# FIXME\n"})
    report = run_audit(fx, head)
    assert set(report.flagged) == {"lint", "tests", "props"}


def test_flagged_check_removes_auto_merge(fx):
    hollow = CONTRACT.replace('run: "sh tools/run.sh tests/properties"', 'run: "true"')
    head = fx.commit("hollow-props", fx.trunk, {".factory/repo.yaml": hollow})
    report = run_audit(fx, head)
    assert report.flagged == ["props"]
    assert any("property" in reason for reason in report.review)


def test_flags_a_repository_with_only_static_checks(fx):
    only_static = """\
version: 1
environment: {containerfile: .factory/Containerfile}
checks:
  - {id: lint, kind: static, run: "true"}
approvers: [owner]
"""
    head = fx.commit("static", fx.trunk, {".factory/repo.yaml": only_static})
    report = run_audit(fx, head)
    assert report.all_static and not report.healthy


def test_flags_a_check_that_covers_nothing(fx):
    nothing = CONTRACT.replace('covers: ["src/calc/**"]', 'covers: ["src/nowhere/**"]')
    head = fx.commit("nothing", fx.trunk, {".factory/repo.yaml": nothing})
    assert run_audit(fx, head).flagged == ["props"]


def test_invalid_contract_is_reported(fx):
    head = fx.commit("bad", fx.trunk, {".factory/repo.yaml": "version: 9\n"})
    assert run_audit(fx, head).problems


@pytest.mark.parametrize("python", [True, False])
def test_scaffold_writes_a_valid_contract(tmp_path, python):
    if python:
        (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n")
        (tmp_path / "uv.lock").write_text("")
    assert scaffold.write(tmp_path, owner="someone") == [
        ".factory/repo.yaml", ".factory/Containerfile", "CODEOWNERS"]
    contract = load_contract((tmp_path / ".factory/repo.yaml").read_text())
    assert contract.approvers == ("someone",)
    # Conservative by default: source code does not auto-merge until the owner adds a rule.
    assert contract.review_reason("src/pkg/a.py") is not None
    assert scaffold.write(tmp_path, owner="someone") == []  # never overwrites


CONFIG = RepoConfig("t", "o/r", "sandbox/main", "sandbox/feature/", "sandbox/work/", ("o",))


@pytest.mark.parametrize("base, head, same_repo, kind, slug, component", [
    ("sandbox/feature/heat", "sandbox/work/heat/bdf2", True, Kind.COMPONENT, "heat", "bdf2"),
    ("sandbox/feature/heat", "sandbox/work/heat/brief", True, Kind.BRIEF, "heat", None),
    ("sandbox/main", "sandbox/feature/heat", True, Kind.ACCEPTANCE, "heat", None),
    ("sandbox/main", "sandbox/work/init", True, Kind.OWNER, None, None),
    ("main", "anything", True, Kind.NOT_OURS, None, None),
    ("sandbox/feature/heat", "sandbox/work/heat/bdf2", False, Kind.UNSUPPORTED, None, None),
    ("sandbox/main", "evil", False, Kind.UNSUPPORTED, None, None),
    ("sandbox/feature/heat", "sandbox/work/other/bdf2", True, Kind.UNSUPPORTED, "heat", None),
    ("sandbox/feature/heat", "sandbox/work/heat/a/b", True, Kind.UNSUPPORTED, "heat", None),
    ("sandbox/feature/heat", "sandbox/work/heat/sync", True, Kind.UNSUPPORTED, "heat", None),
    ("sandbox/feature/heat", "sandbox/work/heat/decision-1", True, Kind.UNSUPPORTED, "heat",
     None),
    ("sandbox/feature/a/b", "sandbox/work/a/x", True, Kind.NOT_OURS, None, None),
])
def test_classify(base, head, same_repo, kind, slug, component):
    target = classify(CONFIG, base, head, same_repo)
    assert (target.kind, target.slug, target.component) == (kind, slug, component)
