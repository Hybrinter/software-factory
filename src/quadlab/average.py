"""Average value of a function over an interval."""

from collections.abc import Callable

from quadlab._validate import _check_panels
from quadlab.trapezoid import trapezoid


def average(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Return the average of `f` between `a` and `b`, by the trapezoid rule with `n` panels."""
    if a == b:
        _check_panels(n)
        return float(f(a))
    return trapezoid(f, a, b, n) / (b - a)
