# A5
import pytest

from quadlab.samples import integrate_samples


@pytest.mark.parametrize(
    ("points", "values"),
    [
        ([0.0, 1.0, 2.0], [1.0, 2.0]),
        ([0.0, 1.0], [1.0, 2.0, 3.0]),
        ([], []),
    ],
)
def test_raises_value_error(points, values):
    with pytest.raises(ValueError):
        integrate_samples(points, values)
