# A4
import json
import os
from pathlib import Path

import pytest

from statlab.trend import percentile


def _record_evidence(row: str, name: str, value: float, limit: float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if not path:
        return
    record = {"row": row, "name": name, "value": value, "limit": limit, "relation": relation}
    with Path(path).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")


def test_percentile_values():
    cases = [
        ([1, 2, 3, 4, 5], 50, 3.0),
        ([0, 10], 25, 2.5),
        ([3, 1, 2], 0, 1.0),
        ([3, 1, 2], 100, 3.0),
        (range(2000), 2.5, 49.975),
        (range(2000), 97.5, 1949.025),
    ]
    results = [(percentile(values, q), expected) for values, q, expected in cases]
    worst = max(abs(actual - expected) for actual, expected in results)
    _record_evidence("A4", "largest absolute error", worst, 1e-12, "<=")

    for actual, expected in results:
        assert abs(actual - expected) <= 1e-12


@pytest.mark.parametrize(
    "values, q",
    [
        ([], 50),
        ([1, 2, 3], -0.1),
        ([1, 2, 3], -1),
        ([1, 2, 3], 100.1),
        ([1, 2, 3], 101),
    ],
)
def test_percentile_errors(values, q):
    with pytest.raises(ValueError):
        percentile(values, q)
