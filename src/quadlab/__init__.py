"""Small numerical quadrature rules."""

from quadlab.adaptive import adaptive_simpson
from quadlab.api import integrate
from quadlab.gauss import gauss2
from quadlab.midpoint import midpoint
from quadlab.simpson import simpson
from quadlab.trapezoid import trapezoid

__all__ = ["adaptive_simpson", "gauss2", "integrate", "midpoint", "simpson", "trapezoid"]
