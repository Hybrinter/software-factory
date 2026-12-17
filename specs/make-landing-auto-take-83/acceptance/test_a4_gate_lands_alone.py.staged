# A4

from __future__ import annotations

import json
import os
from pathlib import Path

from conftest import A1_CHECK, CONTRACT, CUBE, Fixture, plan_yaml
from factory.gate import State, Verdict
from factory.service import GateService, Kind, Target
from fakes import TARGET

ANALYSIS_CONTRACT = (
    CONTRACT
    + "landing: auto\n"
    + "report:\n"
    + '  build: "true"\n'
    + '  output: "report/"\n'
)

ANALYSIS_PLAN = """\
version: 1
slug: study
kind: analysis
components:
  - {name: report, paths: ["report/**"], rows: []}
acceptance: []
judgements:
  - {row: J1, statement: "The numbers hold."}
blast_radius: {}
"""


def _record(name: str, value: int | float, limit: int | float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "row": "A4", "name": name, "value": value, "limit": limit, "relation": relation,
            }) + "\n")


class _StubGitHub:
    def __init__(self, pull: dict) -> None:
        self._pull = pull
        self.merges: list[tuple[int, str]] = []

    def pull(self, number: int) -> dict:
        assert number == self._pull["number"]
        return dict(self._pull)

    def report_check(self, name: str, sha: str, conclusion: str | None, title: str,
                     summary: str) -> None:
        return None

    def request(self, method: str, path: str, body=None) -> tuple[int, dict]:
        return 200, {}

    def merge(self, number: int, sha: str) -> tuple[bool, str]:
        self.merges.append((number, sha))
        return True, "merged"


def _seed_acceptances(gate: GateService, count: int) -> None:
    for i in range(1, count + 1):
        gate.append({
            "at": f"2026-01-01T00:{i:02d}:00Z",
            "repo": TARGET.repo,
            "target": TARGET.name,
            "pr": i,
            "kind": "acceptance",
            "slug": f"feat-{i}",
            "state": "green",
            "merged": True,
        })


def _run_case(
    tmp_path: Path,
    name: str,
    *,
    contract_text: str,
    clean_count: int,
    analysis: bool = False,
    observe_error: bool = False,
) -> tuple[int, list[dict]]:
    fixture = Fixture(tmp_path / f"repo-{name}")
    fixture.commit("trunk", "trunk", {".factory/repo.yaml": contract_text}, "contract")
    if analysis:
        slug = "study"
        head = fixture.commit(
            f"feat/{slug}",
            "trunk",
            {
                f"specs/{slug}/brief.md": "# Study\n",
                f"specs/{slug}/plan.yaml": ANALYSIS_PLAN,
                "report/summary.md": "1.0\n",
            },
            "analysis",
        )
    else:
        slug = "cube"
        head = fixture.commit(
            f"feat/{slug}",
            "trunk",
            {
                "specs/cube/brief.md": "# Cube\n",
                "specs/cube/plan.yaml": plan_yaml({"A1": A1_CHECK}),
                "specs/cube/acceptance/test_a1.sh.staged": A1_CHECK,
                "src/calc/cube.sh": CUBE,
                "tests/acceptance/test_a1.sh": A1_CHECK,
            },
            "feature",
        )

    pull = {
        "number": 200,
        "state": "open",
        "base": {"ref": "trunk"},
        "head": {"ref": f"feat/{slug}", "sha": head},
        "body": "",
    }
    github = _StubGitHub(pull)

    gate = GateService.__new__(GateService)
    gate.config = TARGET
    gate.state = tmp_path / f"state-{name}"
    gate.mirror = fixture.repo
    gate.runners = []
    gate.github = github
    _seed_acceptances(gate, clean_count)

    if observe_error:
        def _fail() -> list[dict]:
            raise RuntimeError("github unavailable")

        gate.observe = _fail
    else:
        gate.observe = lambda: []

    gate.decide = lambda _pull: (
        Target(Kind.ACCEPTANCE, slug=slug),
        Verdict(State.GREEN, f"Acceptance of {slug}"),
        head,
        False,
    )

    gate.handle(200)
    pr_records = [r for r in gate.records() if r.get("pr") == 200]
    return len(github.merges), pr_records


def test_a4(tmp_path: Path) -> None:
    auto_contract = CONTRACT + "landing: auto\n"
    approve_contract = CONTRACT + "landing: approve\n"

    m_auto_10, rec_auto_10 = _run_case(
        tmp_path, "auto-10", contract_text=auto_contract, clean_count=10
    )
    m_auto_9, rec_auto_9 = _run_case(
        tmp_path, "auto-9", contract_text=auto_contract, clean_count=9
    )
    m_approve_10, rec_approve_10 = _run_case(
        tmp_path, "approve-10", contract_text=approve_contract, clean_count=10
    )
    m_analysis_10, rec_analysis_10 = _run_case(
        tmp_path, "analysis-10", contract_text=ANALYSIS_CONTRACT, clean_count=10, analysis=True
    )
    m_error, rec_error = _run_case(
        tmp_path, "error-10", contract_text=auto_contract, clean_count=10, observe_error=True
    )

    _record("merge calls (auto, 10 clean)", m_auto_10, 1, "==")
    _record("merge calls (auto, 9 clean)", m_auto_9, 0, "==")
    _record("merge calls (approve, 10 clean)", m_approve_10, 0, "==")
    _record("merge calls (analysis, 10 clean)", m_analysis_10, 0, "==")
    _record("merge calls (observe error)", m_error, 0, "==")

    assert m_auto_10 == 1
    assert m_auto_9 == 0
    assert m_approve_10 == 0
    assert m_analysis_10 == 0
    assert m_error == 0

    for records, expected_clean, expected_mode, expected_alone in (
        (rec_auto_10, 10, "auto", True),
        (rec_auto_9, 9, "auto", False),
        (rec_approve_10, 10, "approve", False),
        (rec_analysis_10, 10, "auto", False),
        (rec_error, 10, "auto", False),
    ):
        assert records
        for entry in records:
            landing = entry.get("landing")
            assert isinstance(landing, dict)
            assert landing["clean"] == expected_clean
            assert landing["mode"] == expected_mode
            assert landing["alone"] is expected_alone

    for entry in rec_error:
        assert entry["landing"].get("error")
