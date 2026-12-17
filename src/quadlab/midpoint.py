"""The composite midpoint rule."""

from collections.abc import Callable


def midpoint(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Integrate `f` over [a, b] with `n` equal panels, sampling each panel's midpoint.

    Second-order accurate; exact for straight lines.
    """
    if n < 1:
        raise ValueError("n must be at least 1")
    h = (b - a) / n
    total = 0.0
    for i in range(n):
        total += f(a + (i + 0.5) * h)
    return total * h
