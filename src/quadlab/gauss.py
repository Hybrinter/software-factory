"""The composite two-point Gauss-Legendre rule."""

from collections.abc import Callable

_OFFSET = 0.5 / 3**0.5  # half the node spacing, as a fraction of the panel width


def gauss2(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Integrate `f` over [a, b] with `n` panels, two evaluations per panel.

    Exact for cubics.
    """
    if n < 1:
        raise ValueError("n must be at least 1")
    h = (b - a) / n
    total = 0.0
    for i in range(n):
        mid = a + (i + 0.5) * h
        total += f(mid - _OFFSET * h) + f(mid + _OFFSET * h)
    return total * h / 2
