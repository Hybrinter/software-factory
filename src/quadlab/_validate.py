"""Shared argument validation for quadrature rules."""


def _check_panels(n: int) -> None:
    """Raise ValueError if `n` is not a valid number of panels."""
    if n < 1:
        raise ValueError("n must be at least 1")
