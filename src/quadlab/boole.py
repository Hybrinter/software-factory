"""The composite Boole's rule."""

from collections.abc import Callable


def boole(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Integrate `f` over [a, b] with `n` equal panels. Sixth-order accurate."""
    if n < 4 or n % 4 != 0:
        raise ValueError("n must be a multiple of 4 and at least 4")
    h = (b - a) / n
    weights = (14, 32, 12, 32)
    total = 7 * (f(a) + f(b))
    for i in range(1, n):
        total += weights[i % 4] * f(a + i * h)
    return float(total * 2 * h / 45)
