# A3
import math

import pytest

from quadlab.simpson import simpson


@pytest.mark.parametrize("n", [3, 1, 0])
def test_invalid_n(n):
    with pytest.raises(ValueError):
        simpson(math.sin, 0.0, 1.0, n)
