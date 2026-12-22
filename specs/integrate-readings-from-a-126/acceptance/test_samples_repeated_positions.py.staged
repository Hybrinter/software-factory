# A2
import json
import os

from quadlab.samples import integrate_samples

CASES = [
    ([0.0, 1.0, 1.0, 3.0], [0.0, 2.0, 4.0, 1.0], 7.0),
    ([1.0, 0.0, 1.0, 3.0, 1.0], [2.0, 0.0, 5.0, 1.0, 3.0], 5.5),
    ([0.0, 0.0, 2.0], [3.0, 1.0, 2.0], 3.0),
]


def test_three_logs():
    errors = [abs(integrate_samples(points, values) - area) for points, values, area in CASES]
    evidence_path = os.environ.get("FACTORY_EVIDENCE")
    if evidence_path:
        record = {
            "row": "A2",
            "file": "tests/acceptance/test_samples_repeated_positions.py",
            "name": "largest absolute error",
            "value": float(max(errors)),
            "limit": 1e-12,
            "relation": "<=",
        }
        with open(evidence_path, "a", encoding="utf-8") as evidence_file:
            evidence_file.write(json.dumps(record) + "\n")
    assert all(error <= 1e-12 for error in errors), errors
