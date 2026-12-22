# A1
import json
import os

from quadlab.three_eighths import three_eighths


def test_cubic_integral():
    result = three_eighths(lambda x: x**3, 0.0, 1.0, 3)
    error = abs(result - 0.25)
    evidence_path = os.environ.get("FACTORY_EVIDENCE")
    if evidence_path:
        record = {
            "row": "A1",
            "file": "tests/acceptance/test_three_eighths_cubic_exact.py",
            "name": "absolute error",
            "value": float(error),
            "limit": 1e-12,
            "relation": "<=",
        }
        with open(evidence_path, "a", encoding="utf-8") as evidence_file:
            evidence_file.write(json.dumps(record) + "\n")
    assert error <= 1e-12
