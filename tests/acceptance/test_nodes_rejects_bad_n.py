# A5
import pytest

from quadlab.nodes import nodes


@pytest.mark.parametrize("n", [0, -1])
def test_invalid_n(n):
    with pytest.raises(ValueError):
        nodes(0.0, 1.0, n)
