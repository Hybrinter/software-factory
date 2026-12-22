# A1
import json
import os

from quadlab.average import average

LIMIT = 1e-12


def square(x):
    return x**2


CASES = [
    (square, 0.0, 2.0, 2, 1.5),
    (square, 1.0, 3.0, 2, 4.5),
    (lambda x: 1, 0, 2, 2, 1.0),
]


def test_three_calls():
    results = [average(f, a, b, n) for f, a, b, n, _ in CASES]
    errors = [abs(result - case[-1]) for result, case in zip(results, CASES, strict=True)]
    evidence_path = os.environ.get("FACTORY_EVIDENCE")
    if evidence_path:
        record = {
            "row": "A1",
            "file": "tests/acceptance/test_average_known_values.py",
            "name": "largest absolute error",
            "value": float(max(errors)),
            "limit": LIMIT,
            "relation": "<=",
        }
        with open(evidence_path, "a", encoding="utf-8") as evidence_file:
            evidence_file.write(json.dumps(record) + "\n")
    assert all(error <= LIMIT for error in errors), errors
    assert all(isinstance(result, float) for result in results), results
