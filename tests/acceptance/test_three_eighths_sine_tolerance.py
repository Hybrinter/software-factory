# A2
import json
import math
import os

from quadlab.three_eighths import three_eighths


def test_sine_integral():
    result = three_eighths(math.sin, 0.0, math.pi, 60)
    error = abs(result - 2.0)
    evidence_path = os.environ.get("FACTORY_EVIDENCE")
    if evidence_path:
        record = {
            "row": "A2",
            "file": "tests/acceptance/test_three_eighths_sine_tolerance.py",
            "name": "absolute error",
            "value": float(error),
            "limit": 1e-5,
            "relation": "<=",
        }
        with open(evidence_path, "a", encoding="utf-8") as evidence_file:
            evidence_file.write(json.dumps(record) + "\n")
    assert error <= 1e-5
