"""A1 (deliberately weak): passes before the component exists."""

from quadlab import trapezoid


def test_trapezoid_still_works():
    assert abs(trapezoid(lambda x: x, 0.0, 2.0, 4) - 2.0) < 1e-12
