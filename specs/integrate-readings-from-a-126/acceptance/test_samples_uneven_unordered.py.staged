# A1
import json
import os

from quadlab.samples import integrate_samples


def test_three_readings():
    points = [4.0, 0.0, 1.0]
    values = [2.0, 0.0, 3.0]
    result = integrate_samples(points, values)
    error = abs(result - 9.0)
    evidence_path = os.environ.get("FACTORY_EVIDENCE")
    if evidence_path:
        record = {
            "row": "A1",
            "file": "tests/acceptance/test_samples_uneven_unordered.py",
            "name": "absolute error",
            "value": float(error),
            "limit": 1e-12,
            "relation": "<=",
        }
        with open(evidence_path, "a", encoding="utf-8") as evidence_file:
            evidence_file.write(json.dumps(record) + "\n")
    assert error <= 1e-12
    assert points == [4.0, 0.0, 1.0]
    assert values == [2.0, 0.0, 3.0]
