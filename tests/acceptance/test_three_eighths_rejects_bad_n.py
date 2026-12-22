# A3
import math

import pytest

from quadlab.three_eighths import three_eighths


@pytest.mark.parametrize("n", [4, 2, 0, -3])
def test_invalid_n(n):
    with pytest.raises(ValueError):
        three_eighths(math.sin, 0.0, 1.0, n)
