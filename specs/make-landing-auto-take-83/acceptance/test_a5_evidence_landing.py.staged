# A5

from __future__ import annotations

import json
import os

from factory import evidence
from factory.gate import RowRecord, read_contract, read_plan
from factory.runner import Outcome


def _record(name: str, value: int | float, limit: int | float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "row": "A5", "name": name, "value": value, "limit": limit, "relation": relation,
            }) + "\n")


def test_a5(fx) -> None:
    base = fx.trunk
    head = fx.component_pr()
    contract = read_contract(fx.repo, head)
    plan = read_plan(fx.repo, head, "cube", contract)
    outcomes = [Outcome("tests", "test", fx.repo.tree(head), 0, 1.0)]
    rows = [RowRecord("A1", "tests", "red")]
    merged = {"cube": {"pr": 101, "approved": False}}

    common = dict(
        state="green",
        reasons=[],
        outcomes=outcomes,
        rows=rows,
        seed="1",
        merged=merged,
        samples=[],
    )

    baseline = evidence.report(fx.repo, base, head, plan, contract, **common)
    with_none = evidence.report(fx.repo, base, head, plan, contract, **common, landing=None)
    with_approve = evidence.report(
        fx.repo,
        base,
        head,
        plan,
        contract,
        **common,
        landing={"mode": "approve", "alone": False, "clean": 12, "needed": 10, "reset": None},
    )
    with_auto_alone = evidence.report(
        fx.repo,
        base,
        head,
        plan,
        contract,
        **common,
        landing={"mode": "auto", "alone": True, "clean": 12, "needed": 10, "reset": None},
    )
    with_auto_wait = evidence.report(
        fx.repo,
        base,
        head,
        plan,
        contract,
        **common,
        landing={"mode": "auto", "alone": False, "clean": 7, "needed": 10, "reset": None},
    )

    _record("approve differs from baseline", int(with_approve != baseline), 0, "==")
    _record("none differs from baseline", int(with_none != baseline), 0, "==")

    assert with_none == baseline
    assert with_approve == baseline

    expected_alone = (
        "**Landing.** The gate lands this without your approval: the contract on the trunk "
        "says `landing: auto`, and the record is 12 consecutive clean acceptances (10 needed)."
    )
    expected_wait = (
        "**Landing.** The contract on the trunk says `landing: auto`, but the record is 7 "
        "clean acceptances out of the 10 needed, so this waits for your approval."
    )

    assert expected_alone in with_auto_alone
    assert "Approving this pull request accepts the" not in with_auto_alone
    assert expected_wait in with_auto_wait
    assert "Approving this pull request accepts the feature; the gate then merges it." in (
        with_auto_wait
    )
