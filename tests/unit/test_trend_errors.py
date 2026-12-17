# A3
import pytest

from statlab.trend import bootstrap_slope_interval, bootstrap_slopes, fit_line

INVALID_PAIRS = [
    [],
    [(1.0, 10.0)],
    [(float("nan"), 1.0), (2.0, 2.0)],
    [(float("inf"), 1.0), (2.0, 2.0)],
    [(float("-inf"), 1.0), (2.0, 2.0)],
    [(1.0, float("nan")), (2.0, 2.0)],
    [(1.0, float("inf")), (2.0, 2.0)],
    [(1.0, float("-inf")), (2.0, 2.0)],
    [(3.0, 1.0), (3.0, 2.0)],
    [(5.0, 1.0), (5.0, 2.0), (5.0, 3.0)],
]


@pytest.mark.parametrize("function", [fit_line, bootstrap_slopes, bootstrap_slope_interval])
@pytest.mark.parametrize("pairs", INVALID_PAIRS)
def test_invalid_pairs(function, pairs):
    with pytest.raises(ValueError):
        function(pairs)


@pytest.mark.parametrize("function", [bootstrap_slopes, bootstrap_slope_interval])
def test_zero_resamples(function):
    with pytest.raises(ValueError):
        function([(1.0, 1.0), (2.0, 3.0)], resamples=0)
