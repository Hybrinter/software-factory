import pytest

from quadlab._validate import _check_panels


@pytest.mark.parametrize("n", [0, -1])
def test_rejects_non_positive(n):
    with pytest.raises(ValueError, match="n must be at least 1"):
        _check_panels(n)


def test_accepts_one():
    assert _check_panels(1) is None
