# A2
import pytest

from quadlab.average import average


@pytest.mark.parametrize(("a", "b"), [(0.0, 0.0), (1.5, 1.5), (2, 2.0)])
def test_value_error(a, b):
    with pytest.raises(ValueError, match="range is empty"):
        average(lambda x: x, a, b, 4)
