"""A2: the observed order of convergence of Simpson's rule is at least 3.9."""

import math

from quadlab.simpson import simpson


def test_observed_order():
    errors = [abs(simpson(math.sin, 0.0, math.pi, n) - 2.0) for n in (8, 16, 32, 64)]
    orders = [math.log2(errors[i] / errors[i + 1]) for i in range(3)]
    assert min(orders) >= 3.9
