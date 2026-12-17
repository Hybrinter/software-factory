"""The composite trapezoid rule."""

from collections.abc import Callable


def trapezoid(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Integrate `f` over [a, b] with `n` equal panels. Second-order accurate."""
    if n < 1:
        raise ValueError("n must be at least 1")
    h = (b - a) / n
    total = 0.5 * (f(a) + f(b))
    for i in range(1, n):
        total += f(a + i * h)
    return total * h
