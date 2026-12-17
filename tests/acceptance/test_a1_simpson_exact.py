"""A1: Simpson's rule integrates cubics exactly."""

import pytest

from quadlab import simpson


@pytest.mark.parametrize("n", [2, 4, 10])
def test_cubic_is_exact(n):
    def f(x):
        return 3 * x**3 - 2 * x**2 + x - 5

    assert simpson(f, 0.0, 2.0, n) == pytest.approx(-4.0 / 3.0, rel=1e-12)
