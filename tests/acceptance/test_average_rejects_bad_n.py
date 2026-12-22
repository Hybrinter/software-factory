# A3
import json
import os

import pytest

from quadlab.average import average

LIMIT = 1e-12


@pytest.mark.parametrize("n", [0, -1])
def test_value_error(n):
    with pytest.raises(ValueError, match="n must be at least 1"):
        average(lambda x: x, 0.0, 1.0, n)


def test_one_panel():
    error = abs(average(lambda x: x, 0.0, 1.0, 1) - 0.5)
    evidence_path = os.environ.get("FACTORY_EVIDENCE")
    if evidence_path:
        record = {
            "row": "A3",
            "file": "tests/acceptance/test_average_rejects_bad_n.py",
            "name": "absolute error for n = 1",
            "value": float(error),
            "limit": LIMIT,
            "relation": "<=",
        }
        with open(evidence_path, "a", encoding="utf-8") as evidence_file:
            evidence_file.write(json.dumps(record) + "\n")
    assert error <= LIMIT
