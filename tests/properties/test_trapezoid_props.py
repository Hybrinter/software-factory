from hypothesis import given
from hypothesis import strategies as st

from quadlab import trapezoid

finite = st.floats(min_value=-100.0, max_value=100.0, allow_nan=False)


@given(m=finite, c=finite, a=finite, width=st.floats(min_value=0.01, max_value=50.0),
       n=st.integers(min_value=1, max_value=64))
def test_exact_for_straight_lines(m, c, a, width, n):
    b = a + width
    exact = 0.5 * m * (b * b - a * a) + c * (b - a)
    assert abs(trapezoid(lambda x: m * x + c, a, b, n) - exact) <= 1e-9 * (1.0 + abs(exact))


@given(a=finite, width=st.floats(min_value=0.01, max_value=50.0),
       n=st.integers(min_value=1, max_value=64))
def test_reversing_the_interval_flips_the_sign(a, width, n):
    b = a + width

    def f(x):
        return x * x

    forward, backward = trapezoid(f, a, b, n), trapezoid(f, b, a, n)
    assert abs(forward + backward) <= 1e-9 * (1.0 + abs(forward))
