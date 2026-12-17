# A3
import math

import pytest

from quadlab.midpoint import midpoint


@pytest.mark.parametrize("n", [0, -1])
def test_invalid_n(n):
    with pytest.raises(ValueError):
        midpoint(math.sin, 0.0, 1.0, n)
