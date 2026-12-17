# Brief: Composite midpoint rule

Request #66. Kind: feature.

One new module, `src/quadlab/midpoint.py`, adds `midpoint(f, a, b, n)`: the composite midpoint rule over `n` equal panels, with the same arguments as `trapezoid`. It evaluates `f` only at the `n` panel midpoints, never at `a` or `b`, and raises `ValueError` when `n` is below 1. The three acceptance rows are exactly those requested, in the requested order, each judged by the `tests` check from a new file in `tests/acceptance/`.

Nothing else changes. `src/quadlab/__init__.py` and every existing test stay as they are, so `quadlab.__all__` remains `["trapezoid"]` and callers use `from quadlab.midpoint import midpoint`. No dependency is added and no protected file is touched.

## Acceptance

Each row is something that will be true when the work is done. Approving this pull request approves the rows, their numbers and the checks that encode them. The last column is what a second model, shown only the check's code, says the check asserts.

| ID | Statement | Kind | Threshold and where it comes from | What the check asserts |
| --- | --- | --- | --- | --- |
| A1 | `midpoint(lambda x: 2 * x + 1, 0.0, 1.0, 1)` equals 2.0 to within 1e-12, because the midpoint rule is exact for straight lines. | exact | abs(result - 2.0) <= 1e-12 (The request (row 1); exactness for straight lines is a property of the method) | Calls midpoint on 2x+1 over [0.0, 1.0] with n=1 and asserts the absolute difference between the result and 2.0 is at most 1e-12, optionally appending an evidence record to the FACTORY_EVIDENCE file if set. |
| A2 | `midpoint(math.sin, 0.0, math.pi, 200)` is within 1e-4 of 2. | tolerance | abs(result - 2.0) <= 1e-4 (The request (row 2); the method's actual error at n=200 is about 2.1e-5 (pi^2 / (12 n^2))) | Calls midpoint on math.sin over [0.0, pi] with n=200 and asserts the absolute difference between the result and 2.0 is at most 1e-4, optionally appending an evidence record to the FACTORY_EVIDENCE file if set. |
| A3 | An `n` below 1 raises `ValueError`: `midpoint(math.sin, 0.0, 1.0, n)` raises `ValueError` for n = 0 and n = -1. | exact | exact: ValueError raised for each of n = 0, -1 (The request (row 3); the sample values of n are a default chosen by the planner) | For n=0 and n=-1, asserts that calling midpoint on math.sin over [0.0, 1.0] raises ValueError; no numeric result is compared. |

## Assumptions

- The rows are exactly the three the owner specified, so there is no separate row for the 'never evaluates f at a or b' behaviour; it is stated in the interface only.
- Row A3 samples n = 0 and n = -1 on `math.sin` over [0.0, 1.0].
- The `ValueError` message text is free; checks assert the exception type only.
- Non-integer `n`, `a > b` and non-finite limits are not validated, matching `trapezoid`.
- The acceptance files go in `tests/acceptance/`, one per row, named `test_midpoint_*.py`, following the Simpson files.
- `docs/notes.md` and `README.md` are not updated; the request did not ask for documentation.

## Interfaces

### Module `src/quadlab/midpoint.py` (new)

Import as `from quadlab.midpoint import midpoint`. The name is **not** re-exported from `quadlab`; `src/quadlab/__init__.py` is unchanged.

```python
from collections.abc import Callable

def midpoint(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Integrate `f` over [a, b] with `n` equal panels. Second-order accurate."""
```

- **Arguments** (same order and meaning as `quadlab.trapezoid.trapezoid`): `f` is called with one float and returns a float; `a` and `b` are the limits; `n` is the number of equal panels.
- **Returns** a Python `float`: `h * sum(f(a + (i + 0.5) * h) for i in range(n))` with `h = (b - a) / n`.
- **Evaluation points**: `f` is called exactly `n` times, at the panel midpoints only. It is never called at `a` or `b`.
- **Errors**: raises the built-in `ValueError` if `n < 1` (e.g. `n` = 0, -1). The check happens before `f` is called. The existing helper `quadlab._validate._check_panels(n)` already does this and may be reused. The message wording is not specified; checks match on the exception type only.
- No requirement that `a < b`; like `trapezoid`, there is no validation of `a`, `b` or `f`.
- Pure Python, standard library only; passes `ruff check .` (line length 100, rules E, F, I, B) with no `# noqa` or `# type: ignore`.

## Blast radius

- Deleted or rewritten: nothing
- New dependencies: nothing
- Existing tests that will change: nothing

One new source file, `src/quadlab/midpoint.py`. `src/quadlab/__init__.py` is not changed, so `tests/unit/test_api.py` (which pins `quadlab.__all__ == ["trapezoid"]`) keeps passing. No protected file needs changing: the three acceptance checks are new files in `tests/acceptance/`, which the `tests` command already collects. The `props` check must still pass for the merge but needs no new file; the builder may add optional tests under `tests/unit/` or `tests/properties/`.

## Components

| Name | What it is | Paths | Rows | Depends on |
| --- | --- | --- | --- | --- |
| midpoint | Add the composite midpoint rule function `midpoint(f, a, b, n)` with validation of `n`. | `src/quadlab/midpoint.py` | A1, A2, A3 | nothing |
