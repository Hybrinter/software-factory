# A6
import json
import os
import random
from pathlib import Path

from statlab.trend import bootstrap_slope_interval


def _record_evidence(row: str, name: str, value: int, limit: int, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if not path:
        return
    record = {"row": row, "name": name, "value": value, "limit": limit, "relation": relation}
    with Path(path).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")


def test_coverage():
    covered = 0
    for k in range(200):
        rng = random.Random(k)
        pairs = [(day, 10.0 + 0.01 * day + rng.gauss(0.0, 0.5)) for day in range(1, 31)]
        interval = bootstrap_slope_interval(pairs, resamples=400, seed=k)
        if interval.lower <= 0.01 <= interval.upper:
            covered += 1

    _record_evidence("A6", "intervals containing true slope", covered, 166, ">=")
    assert covered >= 166
