# A9

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import A1_CHECK, CONTRACT, Fixture, plan_yaml
from factory.gate import State, Verdict
from factory.github import GitHubError
from factory.service import CHECK_NAME, GateService, Kind, Target
from fakes import TARGET

ANALYSIS_PLAN = """\
version: 1
slug: sums
kind: analysis
components:
  - {name: report, paths: ["src/stats/**", "reports/**"], rows: []}
judgements:
  - {row: J1, statement: "Whether the values exceed ten"}
"""


class FakeGitHub:
    def __init__(self, pull_data: dict) -> None:
        self._pull = pull_data
        self.checks: list[tuple[str, str, str | None, str, str]] = []
        self.merges: list[tuple[int, str]] = []

    def pull(self, number: int) -> dict:
        return self._pull

    def report_check(self, name: str, sha: str, conclusion: str | None, title: str,
                     summary: str) -> None:
        self.checks.append((name, sha, conclusion, title, summary))

    def merge(self, number: int, sha: str) -> tuple[bool, str]:
        self.merges.append((number, sha))
        return True, "merged"


def _run_case(
    fx: Fixture,
    state: Path,
    *,
    landing: str,
    plan_kind: str,
    clean: int,
    approved: bool,
    observe_fails: bool,
) -> tuple[Verdict | None, list[tuple[str, str, str | None, str, str]], list[tuple], str, str]:
    contract_text = (
        CONTRACT
        + 'report: {build: "sh src/stats/report.sh", output: reports/}\n'
        + f"landing: {landing}\n"
    )
    trunk = fx.commit("trunk", "trunk", {".factory/repo.yaml": contract_text}, "contract")
    if plan_kind == "feature":
        slug = "cube"
        head = fx.commit(f"feat/{slug}", trunk, {
            "specs/cube/brief.md": "# Cube\n",
            "specs/cube/plan.yaml": plan_yaml({"A1": A1_CHECK}),
            "specs/cube/acceptance/test_a1.sh.staged": A1_CHECK,
        }, "feature")
    else:
        slug = "sums"
        head = fx.commit(f"feat/{slug}", trunk, {
            "specs/sums/plan.yaml": ANALYSIS_PLAN,
        }, "analysis")

    number = 50
    pull_data = {
        "number": number,
        "state": "open",
        "base": {"ref": "trunk"},
        "head": {"ref": f"feat/{slug}", "sha": head, "repo": {"full_name": TARGET.repo}},
        "body": "",
    }
    github = FakeGitHub(pull_data)
    gate = GateService.__new__(GateService)
    gate.config = TARGET
    gate.state = state
    gate.mirror = fx.repo
    gate.runners = []
    gate.github = github

    for i in range(clean):
        gate.append({
            "at": f"2026-01-{i + 1:02d}T12:00:00+0000",
            "repo": TARGET.repo,
            "target": TARGET.name,
            "pr": i + 1,
            "kind": "acceptance",
            "slug": f"done-{i + 1}",
            "state": State.GREEN.value,
            "merged": True,
        })

    verdict_title = f"Acceptance of {slug}"
    gate.decide = lambda _pull: (
        Target(Kind.ACCEPTANCE, slug=slug),
        Verdict(State.GREEN, verdict_title, ["All checks passed."]),
        head,
        approved,
    )
    if observe_fails:
        def _fail_observe() -> list[dict]:
            raise GitHubError(502, "bad gateway")

        gate.observe = _fail_observe
    else:
        gate.observe = lambda: []

    reports: list[tuple] = []

    def _write_report(*args, **kwargs) -> str:
        reports.append((args, kwargs))
        return "report"

    gate.write_report = _write_report

    _target, verdict = gate.handle(number)
    return verdict, github.checks, reports, head, verdict_title


@pytest.mark.parametrize(
    "plan_kind, clean, approved, observe_fails, expected_conclusion, expected_title",
    [
        ("feature", 10, False, False, "success", None),
        (
            "feature",
            9,
            False,
            False,
            "action_required",
            "review: 9 clean acceptances out of the 10 needed; waiting for the owner's approval",
        ),
        (
            "analysis",
            10,
            False,
            False,
            "action_required",
            "review: an analysis never lands automatically; waiting for the owner's approval",
        ),
        (
            "feature",
            10,
            False,
            True,
            "action_required",
            "review: the landing record could not be read; waiting for the owner's approval",
        ),
        ("feature", 9, True, False, "success", None),
        ("analysis", 10, True, False, "success", None),
    ],
)
def test_auto_mode(
    fx: Fixture,
    tmp_path: Path,
    plan_kind: str,
    clean: int,
    approved: bool,
    observe_fails: bool,
    expected_conclusion: str,
    expected_title: str | None,
) -> None:
    verdict, checks, reports, head, _title = _run_case(
        fx,
        tmp_path / "state",
        landing="auto",
        plan_kind=plan_kind,
        clean=clean,
        approved=approved,
        observe_fails=observe_fails,
    )
    assert len(checks) == 1
    name, sha, conclusion, title, _summary = checks[0]
    assert name == CHECK_NAME
    assert sha == head
    assert conclusion == expected_conclusion
    if expected_title is not None:
        assert title == expected_title
    assert len(reports) == 1
    assert verdict is not None and verdict.state is State.GREEN


def test_approve_mode(fx: Fixture, tmp_path: Path) -> None:
    verdict, checks, reports, head, verdict_title = _run_case(
        fx,
        tmp_path / "state",
        landing="approve",
        plan_kind="feature",
        clean=9,
        approved=False,
        observe_fails=False,
    )
    assert len(checks) == 1
    name, sha, conclusion, title, _summary = checks[0]
    assert name == CHECK_NAME
    assert sha == head
    assert conclusion == "success"
    assert title == f"green: {verdict_title}"
    assert len(reports) == 1
    assert verdict is not None and verdict.state is State.GREEN
