# Brief: Average of a function over a range

Request #134. Kind: feature.

One new module, `src/quadlab/average.py`, adds `average(f, a, b, n)`. It returns the integral from the existing `trapezoid` rule with `n` panels, divided by `b - a`. If `a` equals `b` it raises a `ValueError` saying the range is empty. A bad `n` gives the same error as `trapezoid`.

The result is the trapezoid estimate of the average, so it is exact for straight lines and approximate for curves. You import it with `from quadlab.average import average`, because `__init__.py` stays as it is. Existing rules and tests are untouched, and there are no new dependencies.

## Acceptance

Each row is something that will be true when the work is done. Approving this pull request approves the rows, their numbers and the checks that encode them. The last column is what a second model, shown only the check's code, says the check asserts.

| ID | Statement | Kind | Threshold and where it comes from | What the check asserts |
| --- | --- | --- | --- | --- |
| A1 | The result is the trapezoid integral divided by the width of the range, as a Python float. For f(x) = x**2: `average(f, 0.0, 2.0, 2)` is 1.5 (integral 3 over width 2) and `average(f, 1.0, 3.0, 2)` is 4.5 (integral 9 over width 2). With int arguments, `average(lambda x: 1, 0, 2, 2)` is the float 1.0. | exact | abs(result - expected) <= 1e-12 for each of the three calls (expected 1.5, 4.5 and 1.0), and each result is a Python float (The request (trapezoid integral divided by b - a); expected values are worked by hand; 1e-12 is the rounding allowance used by existing checks) | Asserts average returns float instances with abs(result - target) <= 1e-12 for (x**2, 0.0, 2.0, 2) against 1.5, (x**2, 1.0, 3.0, 2) against 4.5, and (lambda x: 1, 0, 2, 2) against 1.0. |
| A2 | An empty range raises a `ValueError` that says so: with f(x) = x and n = 4, the calls with (a, b) = (0.0, 0.0), (1.5, 1.5) and (2, 2.0) each raise `ValueError` with a message containing `range is empty`. | exact | exact: ValueError with `range is empty` in its message for each of the three calls (The request; the exact words `range is empty` are the planner's reading of "says the range is empty") | Asserts calling average(lambda x: x, a, b, 4) with (a, b) equal to (0.0, 0.0), (1.5, 1.5), and (2, 2.0) raises ValueError matching "range is empty". |
| A3 | `n` is checked the way `trapezoid` checks it: with f(x) = x, a = 0.0 and b = 1.0, n = 0 and n = -1 each raise `ValueError` with a message containing `n must be at least 1`, while n = 1 is accepted and gives 0.5. | exact | exact: ValueError with `n must be at least 1` in its message for n = 0 and n = -1; abs(result - 0.5) <= 1e-12 for n = 1 (The request; the message is the one `trapezoid` gives today through `_check_panels`; 1e-12 is the rounding allowance used by existing checks) | Asserts average(lambda x: x, 0.0, 1.0, n) raises ValueError matching "n must be at least 1" for n in [0, -1], and for n = 1 satisfies abs(result - 0.5) <= 1e-12. |
| A4 | For any straight line m*x + c, the average is the line's value at the middle of the range, m*(a + b)/2 + c, whichever limit is given first: both `average(f, a, b, n)` and `average(f, b, a, n)` give it. Tested on generated m, c and a from -100 to 100, b = a + width with width from 0.01 to 50, and n from 1 to 64. | invariant | abs(result - exact) <= 1e-9 * (1 + abs(exact)) in both directions for every generated case (A property of the trapezoid rule and of dividing by b - a; tolerance and ranges match the existing trapezoid property tests) | For Hypothesis non-NaN floats m, c, a in [-100.0, 100.0], width in [0.01, 50.0], and integer n in [1, 64], asserts average(m*x+c, a, b, n) and average(m*x+c, b, a, n) with b=a+width satisfy abs(result-exact)/(1.0+abs(exact)) <= 1e-9 where exact=m*(a+b)/2+c. |

## Assumptions

- Reversed limits (`a` greater than `b`) are allowed and give the same average, because that follows from the formula in the request and `trapezoid` accepts them.
- The range is empty only if `a == b` exactly. Limits that differ by a rounding digit are treated as a real, very narrow range.
- If the range is empty and `n` is also bad, a `ValueError` is raised, but which of the two problems it names is left open.
- NaN or infinite limits and function values get no special check, the same as in `trapezoid`.
- `docs/notes.md` is not updated, because the request did not ask for documentation.

## Interfaces

### Module `src/quadlab/average.py` (new)

Import as `from quadlab.average import average`. It is not re-exported from `quadlab`. It must pass `ruff check .` with no `# noqa` or `# type: ignore`.

```python
from collections.abc import Callable

def average(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Return the average of `f` between `a` and `b`, by the trapezoid rule with `n` panels."""
```

- **Returns** `trapezoid(f, a, b, n) / (b - a)` as a Python `float`, using the existing function (`from quadlab.trapezoid import trapezoid`), not a second copy of the rule. Int arguments and an `f` that returns ints are accepted, and the result is still a `float`.
- **Reversed limits** (`a > b`) are allowed. The integral and `b - a` both change sign, so the average is the same as for `(b, a)` up to rounding.
- **Errors**, both the built-in `ValueError`:
  - `a == b` (exact comparison, no tolerance): the message contains the text `range is empty`.
  - `n < 1`: the error raised by `trapezoid` through `_check_panels`, with the message `n must be at least 1`. Let it pass through unchanged; do not add a separate check of `n`.
  - If `a == b` and `n < 1` together, a `ValueError` is raised; which of the two messages it carries is not specified, and checks must not depend on it.

## Blast radius

- Deleted or rewritten: nothing
- New dependencies: nothing
- Existing tests that will change: nothing

One new source file, `src/quadlab/average.py`. `src/quadlab/__init__.py` is unchanged, so `tests/unit/test_api.py`, which pins `quadlab.__all__ == ["trapezoid"]`, keeps passing. No builder needs to change a protected file. The checks are new files in `tests/acceptance/` and `tests/properties/`, which the existing commands already collect.

## Components

| Name | What it is | Paths | Rows | Depends on |
| --- | --- | --- | --- | --- |
| average | Add `average(f, a, b, n)`, the trapezoid integral divided by the width of the range, with an error for an empty range. | `src/quadlab/average.py` | A1, A2, A3, A4 | nothing |
