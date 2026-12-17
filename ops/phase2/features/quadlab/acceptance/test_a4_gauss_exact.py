"""A4: two-point Gauss-Legendre is exact for cubics with two evaluations per panel."""

import pytest

from quadlab.gauss import gauss2


@pytest.mark.parametrize("n", [1, 2, 5])
def test_cubic_is_exact(n):
    def f(x):
        return 3 * x**3 - 2 * x**2 + x - 5

    assert gauss2(f, 0.0, 2.0, n) == pytest.approx(-4.0 / 3.0, rel=1e-12)


def test_two_evaluations_per_panel():
    seen = []

    def f(x):
        seen.append(x)
        return x

    gauss2(f, 0.0, 1.0, 5)
    assert len(seen) == 10
    assert all(0.0 < x < 1.0 for x in seen)


def test_zero_panels_is_rejected():
    with pytest.raises(ValueError):
        gauss2(abs, 0.0, 1.0, 0)
