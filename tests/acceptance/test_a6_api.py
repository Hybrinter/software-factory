"""A6: the package exports every rule and `integrate` dispatches on the rule's name."""

import pytest

import quadlab


def test_public_names():
    assert sorted(quadlab.__all__) == [
        "adaptive_simpson", "gauss2", "integrate", "midpoint", "simpson", "trapezoid"]
    assert all(callable(getattr(quadlab, name)) for name in quadlab.__all__)


@pytest.mark.parametrize("rule", ["trapezoid", "midpoint", "simpson", "gauss2"])
def test_integrate_dispatches_on_the_rule(rule):
    def f(x):
        return x * x

    assert quadlab.integrate(f, 0.0, 3.0, rule=rule, n=6) == getattr(quadlab, rule)(f, 0.0, 3.0, 6)


def test_simpson_is_the_default_rule():
    assert quadlab.integrate(abs, -1.0, 1.0, n=4) == quadlab.simpson(abs, -1.0, 1.0, 4)


def test_an_unknown_rule_is_rejected():
    with pytest.raises(ValueError):
        quadlab.integrate(abs, 0.0, 1.0, rule="romberg", n=4)
