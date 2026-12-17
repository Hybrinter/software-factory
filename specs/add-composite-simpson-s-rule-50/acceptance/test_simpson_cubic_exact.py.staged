# A1
import pytest

from quadlab.simpson import simpson


def test_simpson_is_exact_for_a_cubic():
    assert simpson(lambda x: x**3, 0.0, 1.0, 2) == pytest.approx(0.25, abs=1e-12)
