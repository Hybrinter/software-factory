"""OLS line fit and a seeded pair bootstrap of the slope."""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass

RESAMPLES: int = 2000
SEED: int = 1729


@dataclass(frozen=True)
class Line:
    slope: float
    intercept: float


@dataclass(frozen=True)
class SlopeInterval:
    lower: float
    upper: float
    resamples: int
    seed: int


def _validate(pairs: Sequence[tuple[float, float]]) -> None:
    if len(pairs) < 2:
        raise ValueError("at least 2 pairs are needed")
    for x, y in pairs:
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("days and readings must be finite")
    if all(x == pairs[0][0] for x, _ in pairs):
        raise ValueError("all days are equal")


def _slope(xs: Sequence[float], ys: Sequence[float]) -> float:
    n = len(xs)
    mx = math.fsum(xs) / n
    my = math.fsum(ys) / n
    sxx = math.fsum((x - mx) ** 2 for x in xs)
    sxy = math.fsum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    return sxy / sxx


def fit_line(pairs: Sequence[tuple[float, float]]) -> Line:
    """Ordinary least squares of reading on day."""
    _validate(pairs)
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    slope = _slope(xs, ys)
    intercept = math.fsum(ys) / len(ys) - slope * (math.fsum(xs) / len(xs))
    return Line(slope, intercept)


def percentile(values: Sequence[float], q: float) -> float:
    """Percentile with linear interpolation between order statistics."""
    if len(values) == 0:
        raise ValueError("no values")
    if not all(math.isfinite(v) for v in values):
        raise ValueError("values must be finite")
    if not (0 <= q <= 100):
        raise ValueError("q must be in [0, 100]")
    s = sorted(values)
    if q == 100:
        return float(s[-1])
    h = (len(s) - 1) * q / 100
    lo = math.floor(h)
    return float(s[lo] + (h - lo) * (s[lo + 1] - s[lo]))


def bootstrap_slopes(
    pairs: Sequence[tuple[float, float]],
    resamples: int = RESAMPLES,
    seed: int = SEED,
) -> list[float]:
    """Slopes of `resamples` bootstrap resamples of the pairs."""
    _validate(pairs)
    if resamples < 1:
        raise ValueError("resamples must be at least 1")
    rng = random.Random(seed)
    n = len(pairs)
    slopes: list[float] = []
    while len(slopes) < resamples:
        sample = [pairs[rng.randrange(n)] for _ in range(n)]
        xs = [p[0] for p in sample]
        if all(x == xs[0] for x in xs):
            continue
        slopes.append(_slope(xs, [p[1] for p in sample]))
    return slopes


def bootstrap_slope_interval(
    pairs: Sequence[tuple[float, float]],
    resamples: int = RESAMPLES,
    seed: int = SEED,
) -> SlopeInterval:
    """95% percentile-bootstrap interval for the slope."""
    slopes = bootstrap_slopes(pairs, resamples, seed)
    return SlopeInterval(percentile(slopes, 2.5), percentile(slopes, 97.5), resamples, seed)
