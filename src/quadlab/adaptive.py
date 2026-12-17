"""Adaptive Simpson quadrature."""

from collections.abc import Callable


def adaptive_simpson(
    f: Callable[[float], float],
    a: float,
    b: float,
    tol: float,
    max_depth: int = 50,
) -> float:
    """Integrate `f` over [a, b] to within about `tol` by adaptive Simpson.

    Each panel's Simpson estimate is compared with the sum over its two halves.
    A panel is halved again only while that difference exceeds fifteen times
    its share of `tol` (half its parent's share), or until `max_depth` levels
    of halving are reached. Function values are reused, so each refinement
    costs two new evaluations. `tol` at or below zero raises `ValueError`.
    """
    if tol <= 0:
        raise ValueError("tol must be positive")
    fa, fm, fb = f(a), f((a + b) / 2), f(b)
    whole = (b - a) * (fa + 4 * fm + fb) / 6
    return _refine(f, a, b, fa, fm, fb, whole, tol, max_depth)


def _refine(
    f: Callable[[float], float],
    a: float,
    b: float,
    fa: float,
    fm: float,
    fb: float,
    whole: float,
    tol: float,
    depth: int,
) -> float:
    m = (a + b) / 2
    lm, rm = (a + m) / 2, (m + b) / 2
    flm, frm = f(lm), f(rm)
    left = (m - a) * (fa + 4 * flm + fm) / 6
    right = (b - m) * (fm + 4 * frm + fb) / 6
    diff = left + right - whole
    if depth <= 0 or abs(diff) <= 15 * tol:
        return left + right + diff / 15
    return _refine(f, a, m, fa, flm, fm, left, tol / 2, depth - 1) + _refine(
        f, m, b, fm, frm, fb, right, tol / 2, depth - 1
    )
