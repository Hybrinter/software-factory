# Brief: Average of a function over a range

Request #134. Kind: feature.

One new module, `src/quadlab/average.py`, adds `average(f, a, b, n)`. It returns the integral from the existing `trapezoid` rule with `n` panels, divided by `b - a`. If `a` equals `b` it returns `f(a)`, with no error. A bad `n` gives the same error as `trapezoid`, also when `a` equals `b`.

The result is the trapezoid estimate of the average, so it is exact for straight lines and approximate for curves. You import it with `from quadlab.average import average`, because `__init__.py` stays as it is. The existing rules and their tests are untouched, and there are no new dependencies. The one check rewritten is this feature's own check for the old empty-range error.

## Acceptance

Each row is something that will be true when the work is done. Approving this pull request approves the rows, their numbers and the checks that encode them. The last column is what a second model, shown only the check's code, says the check asserts.

| ID | Statement | Kind | Threshold and where it comes from | What the check asserts |
| --- | --- | --- | --- | --- |
| A1 | The result is the trapezoid integral divided by the width of the range, as a Python float. For f(x) = x**2: `average(f, 0.0, 2.0, 2)` is 1.5 (integral 3 over width 2) and `average(f, 1.0, 3.0, 2)` is 4.5 (integral 9 over width 2). With int arguments, `average(lambda x: 1, 0, 2, 2)` is the float 1.0. | exact | abs(result - expected) <= 1e-12 for each of the three calls (expected 1.5, 4.5 and 1.0), and each result is a Python float (The request (trapezoid integral divided by b - a); expected values are worked by hand; 1e-12 is the rounding allowance used by existing checks) | Asserts average returns float instances with abs(result - target) <= 1e-12 for (x**2, 0.0, 2.0, 2) against 1.5, (x**2, 1.0, 3.0, 2) against 4.5, and (lambda x: 1, 0, 2, 2) against 1.0. |
| A2 | An empty range is not an error: if a equals b, the result is f(a) as a Python float. With f(x) = x**2 + 1 and n = 4, the calls with (a, b) = (0.0, 0.0), (1.5, 1.5) and (2, 2.0) return 1.0, 3.25 and 5.0. A bad `n` is still rejected there: with the same f and a = b = 1.5, n = 0 and n = -1 each raise `ValueError` with a message containing `n must be at least 1`. | exact | exact: result == expected for each of the three calls (expected 1.0, 3.25 and 5.0), and each result is a Python float; ValueError with `n must be at least 1` in its message for n = 0 and n = -1 (The owner's comment (if a equals b, return f(a)); expected values are worked by hand; the error for a bad n follows from the request (`n` is checked the way `trapezoid` checks it)) | Asserts average(x**2+1, a, b, 4) for (0.0, 0.0), (1.5, 1.5), (2, 2.0) equals [1.0, 3.25, 5.0] as floats, and for (1.5, 1.5) with n in [0, -1] raises ValueError matching "n must be at least 1". |
| A3 | `n` is checked the way `trapezoid` checks it: with f(x) = x, a = 0.0 and b = 1.0, n = 0 and n = -1 each raise `ValueError` with a message containing `n must be at least 1`, while n = 1 is accepted and gives 0.5. | exact | exact: ValueError with `n must be at least 1` in its message for n = 0 and n = -1; abs(result - 0.5) <= 1e-12 for n = 1 (The request; the message is the one `trapezoid` gives today through `_check_panels`; 1e-12 is the rounding allowance used by existing checks) | Asserts average(lambda x: x, 0.0, 1.0, n) raises ValueError matching "n must be at least 1" for n in [0, -1], and for n = 1 satisfies abs(result - 0.5) <= 1e-12. |
| A4 | For any straight line m*x + c, the average is the line's value at the middle of the range, m*(a + b)/2 + c, whichever limit is given first: both `average(f, a, b, n)` and `average(f, b, a, n)` give it. Tested on generated m, c and a from -100 to 100, b = a + width with width from 0.01 to 50, and n from 1 to 64. | invariant | abs(result - exact) <= 1e-9 * (1 + abs(exact)) in both directions for every generated case (A property of the trapezoid rule and of dividing by b - a; tolerance and ranges match the existing trapezoid property tests) | For Hypothesis non-NaN floats m, c, a in [-100.0, 100.0], width in [0.01, 50.0], and integer n in [1, 64], asserts average(m*x+c, a, b, n) and average(m*x+c, b, a, n) with b=a+width satisfy abs(result-exact)/(1.0+abs(exact)) <= 1e-9 where exact=m*(a+b)/2+c. |

## Assumptions

- Reversed limits (`a` greater than `b`) are allowed and give the same average, because that follows from the formula in the request and `trapezoid` accepts them.
- The range is empty only if `a == b` exactly. Limits that differ by a rounding digit are treated as a real, very narrow range.
- If the range is empty and `n` is bad, the error for `n` is raised, because the request says `n` is checked the way `trapezoid` checks it.
- For an empty range, `f(a)` is returned as a Python float even if `f` returns an int, the same as for any other range.
- NaN or infinite limits and function values get no special check, the same as in `trapezoid`.
- `docs/notes.md` is not updated, because the request did not ask for documentation.

## Interfaces

### Module `src/quadlab/average.py`

Import as `from quadlab.average import average`. It is not re-exported from `quadlab`. It must pass `ruff check .` with no `# noqa` or `# type: ignore`.

```python
from collections.abc import Callable

def average(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Return the average of `f` between `a` and `b`, by the trapezoid rule with `n` panels."""
```

- **Returns**, when `a != b`, `trapezoid(f, a, b, n) / (b - a)` as a Python `float`, using the existing function (`from quadlab.trapezoid import trapezoid`), not a second copy of the rule. Int arguments and an `f` that returns ints are accepted, and the result is still a `float`.
- **Empty range**, when `a == b` (exact comparison, no tolerance): returns `float(f(a))` for any valid `n`. No error is raised for the empty range.
- **Reversed limits** (`a > b`) are allowed. The integral and `b - a` both change sign, so the average is the same as for `(b, a)` up to rounding.
- **Errors**: `n < 1` raises the built-in `ValueError` with the message `n must be at least 1`, whether or not `a == b`. This is the error of the existing `_check_panels` (`from quadlab._validate import _check_panels`). When `a != b` it comes through `trapezoid` unchanged; when `a == b`, call `_check_panels(n)` before returning `float(f(a))`. Do not write a second copy of the check or its message.

## Blast radius

- Deleted or rewritten: nothing
- New dependencies: nothing
- Existing tests that will change: nothing

One source file changes, `src/quadlab/average.py`, which this feature added. `tests/acceptance/test_average_rejects_empty_range.py` is this feature's own check for A2. It asserts the old `range is empty` error, so it is written again for the new A2 under the same path, as the row's check and not by the builder; the file name keeps the word `rejects`. No other test asserts the old error, so no builder needs to change an existing test. `src/quadlab/__init__.py`, the existing rules and every test that was there before this feature stay unchanged.

## Components

| Name | What it is | Paths | Rows | Depends on |
| --- | --- | --- | --- | --- |
| average | Provide `average(f, a, b, n)`, the trapezoid integral divided by the width of the range, or `f(a)` when the range is empty. | `src/quadlab/average.py` | A1, A2, A3, A4 | nothing |
