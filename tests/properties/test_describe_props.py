from hypothesis import given
from hypothesis import strategies as st

from statlab import mean, median, variance

VALUES = st.lists(st.floats(min_value=-1e6, max_value=1e6), min_size=2, max_size=40)


@given(VALUES)
def test_mean_and_median_lie_between_the_extremes(values):
    assert min(values) - 1e-9 <= mean(values) <= max(values) + 1e-9
    assert min(values) <= median(values) <= max(values)


@given(VALUES, st.floats(min_value=-1e3, max_value=1e3))
def test_a_shift_moves_the_mean_and_leaves_the_variance(values, shift):
    moved = [v + shift for v in values]
    assert abs(mean(moved) - (mean(values) + shift)) <= 1e-6
    assert abs(variance(moved) - variance(values)) <= 1e-6 * (1 + variance(values))


@given(VALUES)
def test_variance_is_never_negative_and_order_does_not_matter(values):
    assert variance(values) >= 0.0
    assert variance(sorted(values)) == variance(sorted(values, reverse=True))
