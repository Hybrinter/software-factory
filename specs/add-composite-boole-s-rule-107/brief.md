# Brief: Composite Boole's rule

Request #107. Kind: feature.

One new module, `src/quadlab/boole.py`, adds `boole(f, a, b, n)`: the composite Boole's rule over `n` equal panels, with the same arguments as `simpson`. It raises `ValueError` when `n` is not a multiple of 4 or is below 4. The three acceptance rows are the ones requested, in the requested order, and the `tests` check judges them. As you asked, the component `boole` is now `class: core`, because row A2 is a numerical tolerance.

Nothing else changes. `src/quadlab/__init__.py` and every existing test stay as they are, so callers use `from quadlab.boole import boole`. The sixth-order convergence rate is the reason for the feature, but no row measures it, because the request fixes the rows at exactly three.

## Acceptance

Each row is something that will be true when the work is done. Approving this pull request approves the rows, their numbers and the checks that encode them. The last column is what a second model, shown only the check's code, says the check asserts.

| ID | Statement | Kind | Threshold and where it comes from | What the check asserts |
| --- | --- | --- | --- | --- |
| A1 | `boole(lambda x: x**5, 0.0, 1.0, 4)` equals 1/6 to within 1e-12, because Boole's rule is exact for polynomials up to degree five. | exact | abs(result - 1/6) <= 1e-12 (The request (row 1); exactness up to degree five is a property of the method) | Calls boole(lambda x: x**5, 0.0, 1.0, 4) and asserts that the absolute difference between the returned value and 1 / 6 is less than or equal to 1e-12. |
| A2 | `boole(math.sin, 0.0, math.pi, 40)` is within 1e-8 of 2. | tolerance | abs(result - 2.0) <= 1e-8 (The request (row 2); the formula's actual error at n = 40 is about 1.0e-9, computed while planning) | Calls boole(math.sin, 0.0, math.pi, 40) and asserts that the absolute difference between the returned value and 2.0 is less than or equal to 1e-8. |
| A3 | An `n` that is not a multiple of 4, and an `n` below 4, each raise `ValueError`: `boole(math.sin, 0.0, 1.0, n)` raises `ValueError` for n = 6 (above 4, not a multiple), n = 2 (below 4, not a multiple), n = 0 and n = -4 (multiples of 4, but below 4). | exact | exact: ValueError raised for each of n = 6, 2, 0, -4 (The request (row 3); the sample values of n are a default chosen by the planner) | Calls boole(math.sin, 0.0, 1.0, n) for each n in [6, 2, 0, -4] and asserts that each call raises ValueError. |

## Assumptions

- `n` counts individual sub-intervals, as in `simpson`, so `n = 4` is one application of the five-point Boole formula.
- The `n` check is written inside `boole.py`, as `simpson.py` does; the shared `_validate.py` is not changed.
- The `ValueError` message text is free; checks assert the exception type only.
- Non-integer `n`, `a > b` and non-finite limits are not validated, matching `simpson`.
- `docs/notes.md` is not updated, because the request did not ask for documentation.

## Interfaces

### Module `src/quadlab/boole.py` (new)

Import as `from quadlab.boole import boole`. The name is **not** re-exported from `quadlab`.

```python
from collections.abc import Callable

def boole(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Integrate `f` over [a, b] with `n` equal panels. Sixth-order accurate."""
```

- **Arguments** (same order and meaning as `quadlab.simpson.simpson`): `f` takes one float and returns a float; `a` and `b` are the limits; `n` is the number of equal panels (sub-intervals), **not** the number of four-panel groups. `f` is evaluated at the `n + 1` points `x_i = a + i*h`, with `h = (b - a) / n`.
- **Returns** a Python `float`: `(2*h/45) * sum(w_i * f(x_i) for i = 0..n)`, with weights
  - `w_i = 7` for `i = 0` and `i = n`
  - `w_i = 32` for odd `i`
  - `w_i = 12` for `i % 4 == 2`
  - `w_i = 14` for interior `i` with `i % 4 == 0`
- **Errors**: raises the built-in `ValueError` if `n < 4` or `n % 4 != 0` (e.g. `n` = 6, 2, 0, -4), before `f` is called. The message wording is not specified; checks match on the exception type only.
- `a < b` is not required. Like `simpson`, there is no validation of `a`, `b` or `f`.
- Pure Python, standard library only. Must pass `ruff check .` with no `# noqa` or `# type: ignore`.

## Blast radius

- Deleted or rewritten: nothing
- New dependencies: nothing
- Existing tests that will change: nothing

One new source file, `src/quadlab/boole.py`. `src/quadlab/__init__.py` is unchanged, so `tests/unit/test_api.py`, which pins `quadlab.__all__ == ["trapezoid"]`, keeps passing. The builder does not need to change any protected file. The three acceptance checks are new files in `tests/acceptance/`, which the `tests` command already collects.

## Components

| Name | What it is | Paths | Rows | Depends on |
| --- | --- | --- | --- | --- |
| boole | Add the composite Boole's rule function `boole(f, a, b, n)` with validation of `n`. | `src/quadlab/boole.py` | A1, A2, A3 | nothing |
