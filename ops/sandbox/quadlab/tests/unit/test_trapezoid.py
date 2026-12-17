import math

import pytest

from quadlab import trapezoid


def test_linear_is_exact():
    assert trapezoid(lambda x: 2 * x + 1, 0.0, 3.0, 4) == pytest.approx(12.0, rel=1e-14)


def test_sine_converges():
    assert trapezoid(math.sin, 0.0, math.pi, 400) == pytest.approx(2.0, rel=1e-5)


def test_rejects_no_panels():
    with pytest.raises(ValueError):
        trapezoid(math.sin, 0.0, 1.0, 0)
