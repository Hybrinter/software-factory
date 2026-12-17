"""The composite trapezoid rule."""

from collections.abc import Callable

from quadlab._validate import _check_panels


def trapezoid(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Integrate `f` over [a, b] with `n` equal panels. Second-order accurate."""
    _check_panels(n)
    h = (b - a) / n
    total = 0.5 * (f(a) + f(b))
    for i in range(1, n):
        total += f(a + i * h)
    return total * h
