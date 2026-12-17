"""The composite midpoint rule."""

from collections.abc import Callable


def midpoint(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Integrate `f` over [a, b] with `n` equal panels. Second-order accurate."""
    if n < 1:
        raise ValueError("n must be at least 1")
    h = (b - a) / n
    return h * sum(f(a + (i + 0.5) * h) for i in range(n))
