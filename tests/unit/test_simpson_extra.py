import pytest

from quadlab import simpson


def test_rejects_odd_panels():
    with pytest.raises(ValueError):
        simpson(abs, 0.0, 1.0, 3)
