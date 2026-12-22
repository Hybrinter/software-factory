"""Equally spaced sample points."""

from quadlab._validate import _check_panels


def nodes(a: float, b: float, n: int) -> list[float]:
    """Return the `n + 1` equally spaced points from `a` to `b`."""
    _check_panels(n)
    h = (b - a) / n
    return [float(a), *(float(a + i * h) for i in range(1, n)), float(b)]
