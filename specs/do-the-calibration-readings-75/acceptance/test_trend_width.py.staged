# A7
import json
import math
import os
import random
from pathlib import Path

from statlab.trend import bootstrap_slope_interval, fit_line


def _record_evidence(row: str, name: str, value: float, limit: float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if not path:
        return
    record = {"row": row, "name": name, "value": value, "limit": limit, "relation": relation}
    with Path(path).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")


def test_interval_width():
    contained = []
    ratios = []
    for s in range(5):
        rng = random.Random(s)
        pairs = [(day, 10.0 + 0.002 * day + rng.gauss(0.0, 0.05)) for day in range(1, 201)]
        line = fit_line(pairs)
        interval = bootstrap_slope_interval(pairs)

        n = len(pairs)
        mean_x = math.fsum(x for x, _ in pairs) / n
        sxx = math.fsum((x - mean_x) ** 2 for x, _ in pairs)
        rss = math.fsum((y - (line.intercept + line.slope * x)) ** 2 for x, y in pairs)
        se = math.sqrt(rss / (n - 2) / sxx)

        contained.append(interval.lower <= line.slope <= interval.upper)
        ratios.append((interval.upper - interval.lower) / (2.0 * 1.96 * se))

    _record_evidence("A7", "smallest width ratio", min(ratios), 0.85, ">=")
    _record_evidence("A7", "largest width ratio", max(ratios), 1.20, "<=")

    assert all(contained)
    assert all(0.85 <= ratio <= 1.20 for ratio in ratios)
