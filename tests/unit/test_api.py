import quadlab


def test_public_names():
    assert quadlab.__all__ == ["simpson", "trapezoid"]
