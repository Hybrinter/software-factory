import math

import pytest

from quadlab.three_eighths import three_eighths


def test_cubic_is_exact():
    result = three_eighths(lambda x: x**3, 0.0, 1.0, 3)
    assert isinstance(result, float)
    assert abs(result - 0.25) <= 1e-12


def test_composite_uses_interior_weight_two_at_multiples_of_three():
    result = three_eighths(lambda x: 2 * x**3 - 3 * x**2 + 5 * x - 1, -1.0, 2.0, 9)
    # Antiderivative: 0.5*x**4 - x**3 + 2.5*x**2 - x
    # At 2: 8 - 8 + 10 - 2 = 8
    # At -1: 0.5 + 1 + 2.5 + 1 = 5
    assert abs(result - 3.0) <= 1e-12


def test_sine_converges():
    assert abs(three_eighths(math.sin, 0.0, math.pi, 60) - 2.0) <= 1e-5


def test_returns_float_for_int_inputs():
    result = three_eighths(lambda x: 1, 0, 3, 3)
    assert isinstance(result, float)
    assert result == 3.0


@pytest.mark.parametrize("n", [4, 2, 1, 0, -3, -1])
def test_rejects_bad_n_before_calling_f(n):
    called = False

    def integrand(x: float) -> float:
        nonlocal called
        called = True
        return x

    with pytest.raises(ValueError):
        three_eighths(integrand, 0.0, 1.0, n)
    assert not called


def test_reversed_limits_negates_integral():
    forward = three_eighths(math.sin, 0.0, math.pi, 6)
    reverse = three_eighths(math.sin, math.pi, 0.0, 6)
    assert math.isclose(reverse, -forward, rel_tol=1e-15, abs_tol=1e-15)
