import quadlab


def test_public_names():
    assert quadlab.__all__ == [
        "adaptive_simpson", "gauss2", "integrate", "midpoint", "simpson", "trapezoid"]
