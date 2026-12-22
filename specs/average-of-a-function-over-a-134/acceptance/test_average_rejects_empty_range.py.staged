# A2
import json
import os

import pytest

from quadlab.average import average

CASES = [
    (0.0, 0.0, 1.0),
    (1.5, 1.5, 3.25),
    (2, 2.0, 5.0),
]


def square_plus_one(x):
    return x**2 + 1


def test_three_calls():
    results = [average(square_plus_one, a, b, 4) for a, b, _ in CASES]
    expected = [case[-1] for case in CASES]
    errors = [abs(result - value) for result, value in zip(results, expected, strict=True)]
    evidence_path = os.environ.get("FACTORY_EVIDENCE")
    if evidence_path:
        record = {
            "row": "A2",
            "file": "tests/acceptance/test_average_rejects_empty_range.py",
            "name": "largest absolute error",
            "value": float(max(errors)),
            "limit": 0.0,
            "relation": "==",
        }
        with open(evidence_path, "a", encoding="utf-8") as evidence_file:
            evidence_file.write(json.dumps(record) + "\n")
    assert results == expected
    assert all(isinstance(result, float) for result in results), results


@pytest.mark.parametrize("n", [0, -1])
def test_value_error(n):
    with pytest.raises(ValueError, match="n must be at least 1"):
        average(square_plus_one, 1.5, 1.5, n)
