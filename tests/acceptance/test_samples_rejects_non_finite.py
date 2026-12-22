# A6
import math

import pytest

from quadlab.samples import integrate_samples


@pytest.mark.parametrize("entry", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize("replaced", ["points", "values"])
def test_value_error(replaced, entry):
    arguments = {"points": [0.0, 1.0, 2.0], "values": [1.0, 2.0, 3.0]}
    arguments[replaced][1] = entry
    with pytest.raises(ValueError):
        integrate_samples(arguments["points"], arguments["values"])
