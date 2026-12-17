"""Entry point that picks a quadrature rule by name."""

from collections.abc import Callable

from quadlab.gauss import gauss2
from quadlab.midpoint import midpoint
from quadlab.simpson import simpson
from quadlab.trapezoid import trapezoid

_RULES = {
    "trapezoid": trapezoid,
    "midpoint": midpoint,
    "simpson": simpson,
    "gauss2": gauss2,
}


def integrate(
    f: Callable[[float], float], a: float, b: float, *, rule: str = "simpson", n: int = 100
) -> float:
    """Integrate `f` over [a, b] with the named rule and `n` panels."""
    try:
        impl = _RULES[rule]
    except KeyError:
        raise ValueError(f"unknown rule: {rule!r}") from None
    return impl(f, a, b, n)
