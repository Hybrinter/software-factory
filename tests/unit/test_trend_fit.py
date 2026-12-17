# A1
import json
import os
from pathlib import Path

from statlab.trend import fit_line


def _record_evidence(row: str, name: str, value: float, limit: float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if not path:
        return
    record = {"row": row, "name": name, "value": value, "limit": limit, "relation": relation}
    with Path(path).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")


def test_fit_line():
    first = fit_line([(1, 1), (2, 3), (3, 2), (4, 5)])
    second = fit_line([(day, 10 + 0.002 * day) for day in range(1, 241)])

    errors = [
        abs(first.slope - 1.1),
        abs(first.intercept - 0.0),
        abs(second.slope - 0.002),
        abs(second.intercept - 10.0),
    ]
    _record_evidence("A1", "largest absolute error", max(errors), 1e-9, "<=")

    assert abs(first.slope - 1.1) <= 1e-9
    assert abs(first.intercept - 0.0) <= 1e-9
    assert abs(second.slope - 0.002) <= 1e-9
    assert abs(second.intercept - 10.0) <= 1e-9
