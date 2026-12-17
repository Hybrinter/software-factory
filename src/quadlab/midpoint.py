"""The composite midpoint rule."""

from collections.abc import Callable

from quadlab._validate import _check_panels


def midpoint(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Integrate `f` over [a, b] with `n` equal panels. Second-order accurate."""
    _check_panels(n)
    h = (b - a) / n
    return float(h * sum(f(a + (i + 0.5) * h) for i in range(n)))
