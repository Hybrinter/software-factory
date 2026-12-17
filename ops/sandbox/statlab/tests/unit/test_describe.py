import pytest

from statlab import mean, median, variance


def test_mean_of_known_values():
    assert mean([1.0, 2.0, 3.0, 6.0]) == 3.0
    assert mean([5]) == 5.0


def test_mean_does_not_lose_small_terms():
    assert mean([1e16, 1.0, -1e16]) == pytest.approx(1 / 3)


def test_variance_of_known_values():
    assert variance([2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]) == pytest.approx(32 / 7)
    assert variance([3.0, 3.0, 3.0]) == 0.0


def test_median_of_odd_and_even_counts():
    assert median([3.0, 1.0, 2.0]) == 2.0
    assert median([4.0, 1.0, 3.0, 2.0]) == 2.5


@pytest.mark.parametrize("function, values", [
    (mean, []), (median, []), (variance, [1.0]), (mean, [float("nan")]),
    (variance, [1.0, float("inf")]),
])
def test_values_that_cannot_be_summarised_are_refused(function, values):
    with pytest.raises(ValueError):
        function(values)
