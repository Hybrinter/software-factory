"""The composite Simpson's 1/3 rule."""

from collections.abc import Callable


def simpson(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Integrate `f` over [a, b] with `n` equal panels. Fourth-order accurate."""
    if n < 2 or n % 2 != 0:
        raise ValueError("n must be even and at least 2")
    h = (b - a) / n
    total = f(a) + f(b)
    for i in range(1, n):
        total += (4 if i % 2 else 2) * f(a + i * h)
    return float(total * h / 3)
