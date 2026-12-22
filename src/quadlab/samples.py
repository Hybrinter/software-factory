"""Trapezoid rule integration for unevenly spaced, unordered samples."""

import math
from collections.abc import Sequence
from itertools import pairwise


def integrate_samples(points: Sequence[float], values: Sequence[float]) -> float:
    """Integrate readings `values` taken at positions `points`, given in log order."""
    if len(points) != len(values):
        raise ValueError("points and values must have the same length")
    if len(points) == 0:
        raise ValueError("points and values must not be empty")

    latest: dict[float, float] = {}
    for point, value in zip(points, values, strict=True):
        if not math.isfinite(point):
            raise ValueError("points must contain only finite numbers")
        if not math.isfinite(value):
            raise ValueError("values must contain only finite numbers")
        latest[point] = value

    if len(latest) == 1:
        return 0.0

    ordered = sorted(latest.items(), key=lambda item: item[0])
    return math.fsum(
        (x1 - x0) * (y0 + y1) / 2.0
        for (x0, y0), (x1, y1) in pairwise(ordered)
    )
