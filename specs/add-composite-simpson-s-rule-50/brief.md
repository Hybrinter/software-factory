# Brief: Composite Simpson's rule

Request #50. Kind: feature.

One new module, `src/quadlab/simpson.py`, adds `simpson(f, a, b, n)`: the composite Simpson's 1/3 rule over `n` equal panels, with the same arguments as `trapezoid`. It raises `ValueError` when `n` is odd or below 2. Three acceptance rows, exactly as requested and in the requested order, are judged by the `tests` check from new files in `tests/acceptance/`.

Nothing else changes. `src/quadlab/__init__.py` and every existing test stay as they are, so `quadlab.__all__` remains `["trapezoid"]` and callers use `from quadlab.simpson import simpson`. No dependencies are added and no protected file is touched.

## Acceptance

Each row is something that will be true when the work is done. Approving this pull request approves the rows, their numbers and the checks that encode them. The last column is what a second model, shown only the check's code, says the check asserts.

| ID | Statement | Kind | Threshold and where it comes from | What the check asserts |
| --- | --- | --- | --- | --- |
| A1 | `simpson(lambda x: x**3, 0.0, 1.0, 2)` equals 0.25 to within 1e-12, because Simpson's rule is exact for cubics. | exact | abs(result - 0.25) <= 1e-12 (The request (row 1); exactness for cubics is a property of the method) | Calls simpson with the function x**3, bounds 0.0 and 1.0, and fourth argument 2, and asserts the result equals 0.25 within an absolute tolerance of 1e-12. |
| A2 | `simpson(math.sin, 0.0, math.pi, 100)` is within 1e-6 of 2. | tolerance | abs(result - 2.0) <= 1e-6 (The request (row 2); the method's actual error at n=100 is about 1.1e-8) | Calls simpson on math.sin over 0.0 to math.pi with n=100 and asserts the absolute difference from 2.0 is <= 1e-6, appending a JSON evidence record to the FACTORY_EVIDENCE path if that variable is set. |
| A3 | An odd `n`, and an `n` below 2, each raise `ValueError`: `simpson(math.sin, 0.0, 1.0, n)` raises `ValueError` for n = 3 (odd), n = 1 (odd and below 2) and n = 0 (even but below 2). | exact | exact: ValueError raised for each of n = 3, 1, 0 (The request (row 3); the specific sample values of n are a default chosen by the planner) | For each n in 3, 1 and 0, asserts that calling simpson on math.sin over 0.0 to 1.0 with that n raises ValueError; no numeric result is compared. |

## Questions, and the defaults taken

The plan below assumes each default. Reply on this pull request to change one.

1. Should `simpson` also be exported from the package (`from quadlab import simpson`)? Options: No: import only as `quadlab.simpson.simpson`, leave `__init__.py` alone; Yes: add to `__init__.py` and `__all__` (requires changing `tests/unit/test_api.py`). **Default taken: No: import only as `quadlab.simpson.simpson`, leave `__init__.py` alone — the request says so explicitly..**

## Assumptions

- "Simpson's rule" means the composite 1/3 rule on `n` equal panels (`n + 1` evaluation points), not the 3/8 rule.
- The acceptance check files go in `tests/acceptance/`, one per row, named `test_simpson_*.py`, so `pytest -q tests/unit tests/acceptance` finds them.
- Row A3 samples n = 3, 1 and 0; negative n also raises `ValueError` per the interface but is not separately tested.
- The `ValueError` message text is free; checks assert the exception type only.
- Non-integer `n`, `a > b`, and non-finite limits are not validated, matching `trapezoid`.
- `docs/notes.md` is not updated; the request did not ask for documentation.
- The rows were kept to exactly the three the owner specified, so no convergence-order or property row was added.

## Interfaces

### Module `src/quadlab/simpson.py` (new)

Import as `from quadlab.simpson import simpson`. The name is **not** re-exported from `quadlab`; `src/quadlab/__init__.py` is unchanged.

```python
from collections.abc import Callable

def simpson(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    """Integrate `f` over [a, b] with `n` equal panels. Fourth-order accurate."""
```

- **Arguments** (same order and meaning as `quadlab.trapezoid.trapezoid`): `f` is called with one float and returns a float; `a` and `b` are the limits; `n` is the number of equal panels (sub-intervals), so `f` is evaluated at `n + 1` points `a + i*h`, `h = (b - a) / n`.
- **Returns** a Python `float`: `h/3 * (f(a) + f(b) + 4 * sum of f at odd-index points + 2 * sum of f at interior even-index points)`.
- **Errors**: raises the built-in `ValueError` if `n < 2` or `n` is odd (e.g. `n` = 1, 0, -2, 3, 5). The check happens before `f` is called. The message wording is not specified; checks must match on the exception type only.
- No requirement that `a < b`; like `trapezoid`, no validation of `a`, `b` or `f`.
- Pure Python, standard library only; passes `ruff check .` (line length 100, rules E, F, I, B) with no `# noqa` or `# type: ignore`.

## Blast radius

- Deleted or rewritten: nothing
- New dependencies: nothing
- Existing tests that will change: nothing

One new source file, `src/quadlab/simpson.py`. `src/quadlab/__init__.py` is not changed, so the existing `tests/unit/test_api.py` (which pins `quadlab.__all__ == ["trapezoid"]`) keeps passing. No protected file needs changing; the three acceptance checks are new files in `tests/acceptance/`, which the `tests` command already collects. The builder may add optional extra tests under `tests/unit/` or `tests/properties/` but none are required.

## Components

| Name | What it is | Paths | Rows | Depends on |
| --- | --- | --- | --- | --- |
| simpson | Add the composite Simpson's rule function `simpson(f, a, b, n)` with validation of `n`. | `src/quadlab/simpson.py` | A1, A2, A3 | nothing |
