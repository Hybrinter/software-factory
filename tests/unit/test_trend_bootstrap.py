# A5
import json
import os
import random
from pathlib import Path

from statlab.trend import bootstrap_slope_interval, bootstrap_slopes, percentile


def _record_evidence(row: str, name: str, value: float, limit: float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if not path:
        return
    record = {"row": row, "name": name, "value": value, "limit": limit, "relation": relation}
    with Path(path).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")


def test_bootstrap(monkeypatch):
    noisy = [
        (1.0, 1.0),
        (2.0, 3.0),
        (3.0, 2.0),
        (4.0, 5.0),
        (5.0, 4.0),
        (6.0, 7.0),
        (7.0, 5.5),
        (8.0, 8.0),
    ]
    exact_line = [(day, 10.0 + 0.002 * day) for day in range(1, 5)]

    saved_state = random.getstate()
    try:
        default_slopes = bootstrap_slopes(noisy)
        default_interval = bootstrap_slope_interval(noisy)

        monkeypatch.setenv("STATLAB_SEED", "11")
        random.seed(111)
        slopes_first = bootstrap_slopes(noisy, resamples=300, seed=77)
        interval_first = bootstrap_slope_interval(noisy, resamples=300, seed=77)
        repeat_default_slopes = bootstrap_slopes(noisy)
        repeat_default_interval = bootstrap_slope_interval(noisy)

        monkeypatch.setenv("STATLAB_SEED", "22")
        random.seed(999)
        slopes_second = bootstrap_slopes(noisy, resamples=300, seed=77)
        interval_second = bootstrap_slope_interval(noisy, resamples=300, seed=77)

        monkeypatch.delenv("STATLAB_SEED", raising=False)
        random.seed(0)
        slopes_third = bootstrap_slopes(noisy, resamples=300, seed=77)
        interval_third = bootstrap_slope_interval(noisy, resamples=300, seed=77)
    finally:
        random.setstate(saved_state)

    different_seed_slopes = bootstrap_slopes(noisy, resamples=300, seed=78)
    exact_slopes = bootstrap_slopes(exact_line)
    worst_exact_error = max(abs(slope - 0.002) for slope in exact_slopes)
    _record_evidence("A5", "largest exact-line slope error", worst_exact_error, 1e-9, "<=")

    assert len(default_slopes) == 2000
    assert default_interval.resamples == 2000
    assert default_interval.seed == 1729

    assert repeat_default_slopes == default_slopes
    assert repeat_default_interval == default_interval
    assert slopes_first == slopes_second == slopes_third
    assert interval_first == interval_second == interval_third

    assert slopes_first != different_seed_slopes

    assert default_interval.lower == percentile(default_slopes, 2.5)
    assert default_interval.upper == percentile(default_slopes, 97.5)
    assert interval_first.lower == percentile(slopes_first, 2.5)
    assert interval_first.upper == percentile(slopes_first, 97.5)

    assert len(exact_slopes) == 2000
    assert all(abs(slope - 0.002) <= 1e-9 for slope in exact_slopes)
