"""A1: Simpson's rule integrates cubics exactly, and needs an even panel count."""

import pytest

from quadlab.simpson import simpson


@pytest.mark.parametrize("n", [2, 4, 10])
def test_cubic_is_exact(n):
    def f(x):
        return 3 * x**3 - 2 * x**2 + x - 5

    assert simpson(f, 0.0, 2.0, n) == pytest.approx(-4.0 / 3.0, rel=1e-12)


@pytest.mark.parametrize("n", [0, 1, 3, 7])
def test_odd_or_empty_panel_count_is_rejected(n):
    with pytest.raises(ValueError):
        simpson(abs, 0.0, 1.0, n)
