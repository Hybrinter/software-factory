"""A5: adaptive Simpson meets its tolerance and refines only where it has to."""

import math

import pytest

from quadlab.adaptive import adaptive_simpson

EXACT = 10.0 * (math.atan(7.0) + math.atan(3.0))


def peak(x):
    """A narrow peak at 0.3. Its integral over [0, 1] is EXACT."""
    return 1.0 / (1e-2 + (x - 0.3) ** 2)


def test_meets_the_tolerance_on_a_peaked_function():
    assert abs(adaptive_simpson(peak, 0.0, 1.0, 1e-8) - EXACT) <= 1e-6


def test_puts_most_evaluations_near_the_peak():
    seen = []

    def f(x):
        seen.append(x)
        return peak(x)

    adaptive_simpson(f, 0.0, 1.0, 1e-8)
    near = sum(1 for x in seen if abs(x - 0.3) <= 0.2)
    assert len(seen) <= 20000
    assert near > len(seen) / 2


def test_does_not_refine_a_cubic():
    seen = []

    def cubic(x):
        seen.append(x)
        return x**3 - x

    assert adaptive_simpson(cubic, 0.0, 2.0, 1e-10) == pytest.approx(2.0, abs=1e-12)
    assert len(seen) <= 9


def test_a_non_positive_tolerance_is_rejected():
    with pytest.raises(ValueError):
        adaptive_simpson(peak, 0.0, 1.0, 0.0)
