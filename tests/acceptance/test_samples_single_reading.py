# A7
import json
import os

import pytest

from quadlab.samples import integrate_samples


@pytest.mark.parametrize(
    ("points", "values"),
    [
        ([1.0], [2.0]),
        ([1.0, 1.0], [2.0, 3.0]),
    ],
)
def test_returns_float_zero(points, values):
    result = integrate_samples(points, values)
    evidence_path = os.environ.get("FACTORY_EVIDENCE")
    if evidence_path:
        record = {
            "row": "A7",
            "file": "tests/acceptance/test_samples_single_reading.py",
            "name": f"result for points {points}, values {values}",
            "value": float(result),
            "limit": 0.0,
            "relation": "==",
        }
        with open(evidence_path, "a", encoding="utf-8") as evidence_file:
            evidence_file.write(json.dumps(record) + "\n")
    assert isinstance(result, float)
    assert result == 0.0


@pytest.mark.parametrize(
    ("points", "values"),
    [
        ([float("nan")], [2.0]),
        ([1.0], [float("inf")]),
    ],
)
def test_raises_value_error(points, values):
    with pytest.raises(ValueError):
        integrate_samples(points, values)
