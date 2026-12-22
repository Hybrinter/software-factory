# Brief: Simpson's 3/8 rule and sample points

Request #114. Kind: feature.

Two new, independent modules. `src/quadlab/three_eighths.py` adds `three_eighths(f, a, b, n)`, the composite Simpson's 3/8 rule, with the same arguments as `simpson`. `src/quadlab/nodes.py` adds `nodes(a, b, n)`, the `n + 1` equally spaced points from `a` to `b`. Each raises `ValueError` for an invalid `n`. The five acceptance rows are the ones requested, in the requested order.

Nothing else changes: `src/quadlab/__init__.py`, the other modules and all existing tests stay as they are, so callers import from `quadlab.three_eighths` and `quadlab.nodes`. `nodes` lists the points used by the trapezoid, Simpson, 3/8 and Boole rules. It does not list those of `midpoint`, which samples panel centres.

## Acceptance

Each row is something that will be true when the work is done. Approving this pull request approves the rows, their numbers and the checks that encode them. The last column is what a second model, shown only the check's code, says the check asserts.

| ID | Statement | Kind | Threshold and where it comes from | What the check asserts |
| --- | --- | --- | --- | --- |
| A1 | `three_eighths(lambda x: x**3, 0.0, 1.0, 3)` equals 1/4 to within 1e-12, because the rule is exact for polynomials up to degree three. | exact | abs(result - 0.25) <= 1e-12 (The request (row 1); exactness up to degree three is a property of the method) | It calls `three_eighths` with `lambda x: x**3`, 0.0, 1.0, and 3, and asserts that the absolute difference between the return value and 0.25 is less than or equal to 1e-12. |
| A2 | `three_eighths(math.sin, 0.0, math.pi, 60)` is within 1e-5 of 2. | tolerance | abs(result - 2.0) <= 1e-5 (The request (row 2); the formula's actual error at n = 60 is about 1.9e-7, computed while planning) | It calls `three_eighths` with `math.sin`, 0.0, `math.pi`, and 60, and asserts that the absolute difference between the return value and 2.0 is less than or equal to 1e-5. |
| A3 | An `n` that is not a multiple of 3, and an `n` below 3, each raise `ValueError`: `three_eighths(math.sin, 0.0, 1.0, n)` raises `ValueError` for n = 4 (above 3, not a multiple), n = 2 (below 3, not a multiple), n = 0 and n = -3 (multiples of 3, but below 3). | exact | exact: ValueError raised for each of n = 4, 2, 0, -3 (The request (row 3); the sample values of n are a default chosen by the planner) | For each `n` in `[4, 2, 0, -3]`, it asserts that calling `three_eighths` with `math.sin`, 0.0, 1.0, and `n` raises a `ValueError`. |
| A4 | `nodes(0.0, 1.0, 4)` returns exactly `[0.0, 0.25, 0.5, 0.75, 1.0]`. | exact | exact: result == [0.0, 0.25, 0.5, 0.75, 1.0], with no tolerance (The request (row 4); all five values are exact in binary floating point) | Calls nodes(0.0, 1.0, 4) and asserts the result equals, by exact == comparison, the five-element list [0.0, 0.25, 0.5, 0.75, 1.0]. |
| A5 | `nodes(0.0, 1.0, n)` raises `ValueError` for n = 0 and for n = -1. | exact | exact: ValueError raised for each of n = 0, -1 (The request (row 5); the interval 0.0 to 1.0 is a default chosen by the planner) | For each n in 0 and -1, asserts that calling nodes(0.0, 1.0, n) raises ValueError, without checking the exception message. |

## Assumptions

- `n` counts individual panels in both functions, as in `simpson`, so `n = 3` is one application of the four-point 3/8 formula.
- The last point from `nodes` is `b` itself, because `a + n*h` can differ from `b` by rounding. No row measures this beyond A4, because the request fixes the rows at exactly five.
- The multiple-of-3 check is written inside `three_eighths.py`, as `simpson.py` does. `nodes` reuses the existing `_check_panels`; `_validate.py` is not changed.
- The `ValueError` message text is free; checks assert the exception type only.
- Non-integer `n`, `a >= b` and non-finite limits are not validated, matching the existing rules. With `a > b`, `nodes` lists the points in descending order.
- `docs/notes.md` is not updated, because the request did not ask for documentation.

## Interfaces

Neither function is re-exported from `quadlab`. Both modules are pure Python, standard library only, and neither imports the other. They must pass `ruff check .` with no `# noqa` or `# type: ignore`.

### Module `src/quadlab/three_eighths.py` (new)

Import as `from quadlab.three_eighths import three_eighths`.

```python
from collections.abc import Callable

def three_eighths(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Integrate `f` over [a, b] with `n` equal panels. Fourth-order accurate."""
```

- **Arguments**: same order and meaning as `quadlab.simpson.simpson`. `n` is the number of equal panels (sub-intervals), **not** the number of three-panel groups.
- **Returns** a Python `float`: `(3*h/8) * sum(w_i * f(x_i) for i = 0..n)`, with `h = (b - a) / n`, `x_0 = a`, `x_n = b`, `x_i = a + i*h` for interior `i`, and weights
  - `w_i = 1` for `i = 0` and `i = n`
  - `w_i = 2` for interior `i` with `i % 3 == 0`
  - `w_i = 3` for every other `i`
- **Errors**: raises the built-in `ValueError` if `n < 3` or `n % 3 != 0` (e.g. `n` = 4, 2, 0, -3), before `f` is called.

### Module `src/quadlab/nodes.py` (new)

Import as `from quadlab.nodes import nodes`.

```python
def nodes(a: float, b: float, n: int) -> list[float]:
    """Return the `n + 1` equally spaced points from `a` to `b`."""
```

- **Arguments**: `a` and `b` are the first and last points; `n` is the number of equal panels, **not** the number of points.
- **Returns** a new `list` of `n + 1` Python `float`s. The first is exactly `float(a)` and the last is exactly `float(b)`, not a rounded `a + n*h`. Interior point `i` is `a + i*h` with `h = (b - a) / n`, the same expression the existing rules use.
- **Errors**: raises the built-in `ValueError` if `n < 1`. Use the existing `quadlab._validate._check_panels(n)`, as `trapezoid` and `midpoint` do.

For both functions, checks match on the exception type only, not the message. `a < b` is not required, and `a`, `b` and `f` are not validated.

## Blast radius

- Deleted or rewritten: nothing
- New dependencies: nothing
- Existing tests that will change: nothing

Two new source files, `src/quadlab/three_eighths.py` and `src/quadlab/nodes.py`. `src/quadlab/__init__.py` is unchanged, so `tests/unit/test_api.py`, which pins `quadlab.__all__ == ["trapezoid"]`, keeps passing. No builder needs to change a protected file. The five acceptance checks are new files in `tests/acceptance/`, which the `tests` command already collects.

## Components

| Name | What it is | Paths | Rows | Depends on |
| --- | --- | --- | --- | --- |
| three-eighths | Add the composite Simpson's 3/8 rule `three_eighths(f, a, b, n)` with validation of `n`. | `src/quadlab/three_eighths.py` | A1, A2, A3 | nothing |
| nodes | Add `nodes(a, b, n)`, the list of `n + 1` equally spaced sample points, with validation of `n`. | `src/quadlab/nodes.py` | A4, A5 | nothing |
