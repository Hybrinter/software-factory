"""Adaptive Simpson quadrature."""

from collections.abc import Callable


def adaptive_simpson(f: Callable[[float], float], a: float, b: float, tol: float,
                     max_depth: int = 50) -> float:
    """Integrate `f` over [a, b] to within about `tol`, refining only where needed."""
    if tol <= 0:
        raise ValueError("tol must be positive")
    fa, fm, fb = f(a), f(0.5 * (a + b)), f(b)
    whole = (b - a) / 6 * (fa + 4 * fm + fb)
    return _refine(f, a, b, fa, fm, fb, whole, tol, max_depth)


def _refine(f, a, b, fa, fm, fb, whole, tol, depth):
    m = 0.5 * (a + b)
    flm, frm = f(0.5 * (a + m)), f(0.5 * (m + b))
    left = (m - a) / 6 * (fa + 4 * flm + fm)
    right = (b - m) / 6 * (fm + 4 * frm + fb)
    delta = left + right - whole
    if depth <= 0 or abs(delta) <= 15 * tol:
        return left + right + delta / 15
    return (_refine(f, a, m, fa, flm, fm, left, tol / 2, depth - 1)
            + _refine(f, m, b, fm, frm, fb, right, tol / 2, depth - 1))
