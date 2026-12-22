"""Average value of a function over an interval."""

from collections.abc import Callable

from quadlab.trapezoid import trapezoid


def average(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Return the average of `f` between `a` and `b`, by the trapezoid rule with `n` panels."""
    if a == b:
        raise ValueError("range is empty")
    return trapezoid(f, a, b, n) / (b - a)
