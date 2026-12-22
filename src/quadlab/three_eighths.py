"""The composite Simpson's 3/8 rule."""

from collections.abc import Callable


def three_eighths(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Integrate `f` over [a, b] with `n` equal panels. Fourth-order accurate."""
    if n < 3 or n % 3 != 0:
        raise ValueError("n must be a multiple of 3 and at least 3")
    h = (b - a) / n
    total = f(a) + f(b)
    for i in range(1, n):
        total += (2 if i % 3 == 0 else 3) * f(a + i * h)
    return float(total * 3 * h / 8)
