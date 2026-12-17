# A1
import json
import os

from quadlab.midpoint import midpoint


def test_linear_integral():
    result = midpoint(lambda x: 2 * x + 1, 0.0, 1.0, 1)
    error = abs(result - 2.0)
    evidence_path = os.environ.get("FACTORY_EVIDENCE")
    if evidence_path:
        record = {
            "row": "A1",
            "name": "absolute error",
            "value": float(error),
            "limit": 1e-12,
            "relation": "<=",
        }
        with open(evidence_path, "a", encoding="utf-8") as evidence_file:
            evidence_file.write(json.dumps(record) + "\n")
    assert error <= 1e-12
