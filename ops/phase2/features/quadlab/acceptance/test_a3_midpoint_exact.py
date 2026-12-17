"""A3: the composite midpoint rule is exact for straight lines and samples only midpoints."""

import pytest

from quadlab.midpoint import midpoint


@pytest.mark.parametrize("n", [1, 3, 8])
def test_linear_is_exact(n):
    assert midpoint(lambda x: 4 * x - 1, -1.0, 3.0, n) == pytest.approx(12.0, rel=1e-12)


def test_samples_only_panel_midpoints():
    seen = []

    def f(x):
        seen.append(x)
        return 1.0

    assert midpoint(f, 0.0, 1.0, 4) == pytest.approx(1.0, rel=1e-12)
    assert sorted(seen) == pytest.approx([0.125, 0.375, 0.625, 0.875])


def test_zero_panels_is_rejected():
    with pytest.raises(ValueError):
        midpoint(abs, 0.0, 1.0, 0)
