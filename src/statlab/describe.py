"""Summary statistics of a series of readings."""

from __future__ import annotations

import math
from collections.abc import Sequence


def _checked(values: Sequence[float], least: int) -> list[float]:
    found = [float(v) for v in values]
    if len(found) < least:
        raise ValueError(f"needs at least {least} value(s), got {len(found)}")
    if not all(math.isfinite(v) for v in found):
        raise ValueError("every value must be finite")
    return found


def mean(values: Sequence[float]) -> float:
    """The arithmetic mean, summed without accumulating rounding error."""
    found = _checked(values, 1)
    return math.fsum(found) / len(found)


def variance(values: Sequence[float]) -> float:
    """The sample variance: squared deviations from the mean over n - 1."""
    found = _checked(values, 2)
    centre = mean(found)
    return math.fsum((v - centre) ** 2 for v in found) / (len(found) - 1)


def median(values: Sequence[float]) -> float:
    """The middle value, or the mean of the two middle values."""
    found = sorted(_checked(values, 1))
    middle = len(found) // 2
    if len(found) % 2:
        return found[middle]
    return (found[middle - 1] + found[middle]) / 2
