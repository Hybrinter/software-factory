"""Composite two-point Gauss-Legendre quadrature."""

import math
from collections.abc import Callable

_OFFSET = 0.5 / math.sqrt(3.0)


def gauss2(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Integrate `f` over [a, b] with `n` equal panels. Exact for cubics."""
    if n < 1:
        raise ValueError("n must be at least 1")
    h = (b - a) / n
    total = 0.0
    for i in range(n):
        mid = a + (i + 0.5) * h
        total += f(mid - _OFFSET * h) + f(mid + _OFFSET * h)
    return 0.5 * h * total
