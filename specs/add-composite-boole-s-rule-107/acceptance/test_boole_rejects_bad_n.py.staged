# A3
import math

import pytest

from quadlab.boole import boole


@pytest.mark.parametrize("n", [6, 2, 0, -4])
def test_invalid_n(n):
    with pytest.raises(ValueError):
        boole(math.sin, 0.0, 1.0, n)
