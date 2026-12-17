# A2
import json
import math
import os

from quadlab.midpoint import midpoint


def test_sine_integral():
    result = midpoint(math.sin, 0.0, math.pi, 200)
    error = abs(result - 2.0)
    evidence_path = os.environ.get("FACTORY_EVIDENCE")
    if evidence_path:
        record = {
            "row": "A2",
            "name": "absolute error",
            "value": float(error),
            "limit": 1e-4,
            "relation": "<=",
        }
        with open(evidence_path, "a", encoding="utf-8") as evidence_file:
            evidence_file.write(json.dumps(record) + "\n")
    assert error <= 1e-4
