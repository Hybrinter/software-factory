# Brief: Integrate logged readings

Request #126. Kind: feature.

One new module, `src/quadlab/samples.py`, adds `integrate_samples(points, values)`. It puts the readings in order of position, joins neighbours with straight lines (the trapezoid rule with uneven spacing) and returns the area from the lowest position to the highest as one number. Where the log holds several values for one position, the last one logged counts. "Last" means latest in the lists you pass in, so pass the readings in the order they were logged.

A single reading now gives 0.0, as you asked. So does a log whose readings are all at one position, because keeping only the last one leaves a single reading. This changes row A5 and adds row A7; the other rows are as before. Empty lists, lists of different lengths, and NaN or infinite entries still raise `ValueError`. The function does not read log files, smooth the data or estimate an error. Existing code and tests stay as they are, and there are no new dependencies.

## Acceptance

Each row is something that will be true when the work is done. Approving this pull request approves the rows, their numbers and the checks that encode them. The last column is what a second model, shown only the check's code, says the check asserts.

| ID | Statement | Kind | Threshold and where it comes from | What the check asserts |
| --- | --- | --- | --- | --- |
| A1 | Unevenly spaced, out-of-order readings give the area under the straight lines joining them in order of position: `integrate_samples([4.0, 0.0, 1.0], [2.0, 0.0, 3.0])` is 9.0 (1.5 from 0 to 1, plus 7.5 from 1 to 4). Both input lists are unchanged after the call. | exact | abs(result - 9.0) <= 1e-12, and both lists equal their original contents (The request (uneven spacing, entries out of order); 9.0 is worked by hand; 1e-12 is the rounding allowance used by existing checks) | Calls integrate_samples on [4.0, 0.0, 1.0] and [2.0, 0.0, 3.0], asserting abs(result - 9.0) <= 1e-12 and that points and values still equal [4.0, 0.0, 1.0] and [2.0, 0.0, 3.0]. |
| A2 | Where several values are logged for one position, only the last one logged counts. `integrate_samples([0.0, 1.0, 1.0, 3.0], [0.0, 2.0, 4.0, 1.0])` is 7.0 (4 is used at position 1); `integrate_samples([1.0, 0.0, 1.0, 3.0, 1.0], [2.0, 0.0, 5.0, 1.0, 3.0])` is 5.5 (repeats apart in the log; 3 is used at position 1); and `integrate_samples([0.0, 0.0, 2.0], [3.0, 1.0, 2.0])` is 3.0 (repeat at an end point; 1 is used at position 0). | exact | abs(result - expected) <= 1e-12 for each of the three calls, expected 7.0, 5.5 and 3.0 (The owner's answer (keep the last one logged); expected values are worked by hand; 1e-12 is the rounding allowance used by existing checks) | Calls integrate_samples on three point-value pairs—([0.0,1.0,1.0,3.0], [0.0,2.0,4.0,1.0]), ([1.0,0.0,1.0,3.0,1.0], [2.0,0.0,5.0,1.0,3.0]), and ([0.0,0.0,2.0], [3.0,1.0,2.0])—asserting each absolute difference from 7.0, 5.5, and 3.0 respectively is <= 1e-12. |
| A3 | The order of the log matters only among readings at the same position: rearranging the (position, value) pairs in any way that keeps readings at the same position in their original relative order leaves the result the same. Tested on generated logs of 2 to 30 readings, with integer positions from -10 to 10 so that repeats are common, at least two different positions, and values from -100 to 100. Each rearranged log is made by shuffling the list of positions, then giving each position its own values in their original order. | invariant | abs(rearranged - original) <= 1e-9 * (1 + abs(original)) for every generated log (The request (entries not always in order) and the owner's answer (keep the last one logged); tolerance matches the existing property tests; log sizes and ranges are defaults chosen by the planner) | On Hypothesis lists of 2–30 integer-point ([-10,10], >=2 distinct) and float-value ([-100.0,100.0]) pairs, permutes points while keeping same-point value order and asserts integrate_samples outputs satisfy abs(rearranged - original) / (1.0 + abs(original)) <= 1e-9. |
| A4 | Readings taken from a straight line m*x + c give the exact area, whatever the spacing and order: 0.5*m*(b*b - a*a) + c*(b - a), where a and b are the lowest and highest positions. Tested on 2 to 30 distinct positions from -10 to 10 in any order, with m and c from -10 to 10. | invariant | abs(result - exact) <= 1e-9 * (1 + abs(exact)) for every generated log (A property of the trapezoid rule; tolerance matches the existing property tests; ranges are defaults chosen by the planner) | For Hypothesis-generated 2–30 unique floats points and floats m, c in [-10.0, 10.0], calls integrate_samples(points, [m*x+c for x in points]) and asserts abs(result - exact) / (1.0 + abs(exact)) <= 1e-9 against exact=0.5*m*(b*b-a*a)+c*(b-a) where a=min(points), b=max(points). |
| A5 | Lists that do not match, or hold no readings, raise `ValueError`: lists of different lengths (`[0.0, 1.0, 2.0]` with `[1.0, 2.0]`, and `[0.0, 1.0]` with `[1.0, 2.0, 3.0]`) and empty lists (`[]`, `[]`). | exact | exact: ValueError raised for each of the three calls (Default chosen by the planner; `ValueError` is how the existing rules report bad arguments) | Asserts that integrate_samples raises ValueError for ([0.0, 1.0, 2.0], [1.0, 2.0]), ([0.0, 1.0], [1.0, 2.0, 3.0]), and ([], []). |
| A6 | A NaN or infinite entry raises `ValueError` instead of giving a meaningless number: each of NaN, inf and -inf, placed as the middle entry of `points` in one call and of `values` in another, with the other entries taken from points `[0.0, 1.0, 2.0]` and values `[1.0, 2.0, 3.0]`. | exact | exact: ValueError raised for each of the six calls (Default chosen by the planner; NaN has no place in a sorted order, so it could otherwise give a wrong area silently) | Replaces index 1 of points ([0.0, 1.0, 2.0]) or values ([1.0, 2.0, 3.0]) with math.nan, math.inf, or -math.inf across all six combinations and asserts integrate_samples(points, values) raises ValueError. |
| A7 | A single reading gives the float 0.0: `integrate_samples([1.0], [2.0])`. So do readings all at one position: `integrate_samples([1.0, 1.0], [2.0, 3.0])`. A single reading that is not a finite number is still an error: `integrate_samples([float('nan')], [2.0])` and `integrate_samples([1.0], [float('inf')])` raise `ValueError`. | exact | exact: result == 0.0 and is a Python float for the first two calls; ValueError raised for the last two (The owner's comment (a single reading gives 0.0); one position follows from keeping only the last value logged there; the error cases are a planner default, in line with A6) | Asserts that integrate_samples returns a float equal to 0.0 for ([1.0], [2.0]) and ([1.0, 1.0], [2.0, 3.0]), and raises ValueError for ([float("nan")], [2.0]) and ([1.0], [float("inf")]). |

## Your answers

- When the log holds different values for the same position, which value should count? Another answer changes row A2, and keeping the last logged value would also change A3, because log order would then matter. **Keep the last one logged.**

## Assumptions

- Several readings all at one position give 0.0, like a single reading, because only the last one logged is kept.
- Empty lists still raise `ValueError`: with no reading at all, an error is more useful than an area of 0.0.
- "Last logged" means latest in the lists passed in. The function has no timestamps, so if the lists were sorted or rearranged beforehand, the original log order must have been kept among readings at the same position.
- Neighbouring readings are joined by straight lines. Curved fits such as Simpson's rule need regular spacing or can overshoot on uneven, noisy readings.
- The area is signed: stretches where the readings are negative subtract from it.
- Positions count as the same only if exactly equal. Two that differ by a rounding digit are treated as separate, very close readings.
- Gaps in the log are bridged by a straight line, however wide, with no warning. Earlier readings at a repeated position are dropped without a warning too.
- A NaN or infinite value raises an error even if a later reading at the same position would have replaced it.
- The names `samples` and `integrate_samples` are the planner's choice. The function is imported from `quadlab.samples`, because `__init__.py` must not change.
- `docs/notes.md` is not updated, because the request did not ask for documentation.

## Interfaces

### Module `src/quadlab/samples.py` (new)

Import as `from quadlab.samples import integrate_samples`. It is not re-exported from `quadlab`. Standard library only. It must pass `ruff check .` with no `# noqa` or `# type: ignore`.

```python
from collections.abc import Sequence

def integrate_samples(points: Sequence[float], values: Sequence[float]) -> float:
    """Integrate readings `values` taken at positions `points`, given in log order."""
```

- **Arguments**: `values[i]` is the reading at position `points[i]`. The index is the log order: a higher `i` was logged later. Spacing may be uneven, positions need not be sorted, and they may repeat, next to each other or not. Ints are accepted. Neither input is modified.
- **Returns** a Python `float` in every case, computed as follows:
  1. For each distinct position, keep only the reading with the highest index `i`. Earlier readings at that position have no effect on the result. Two positions are the same only if they compare equal (`==`), with no tolerance.
  2. With the distinct positions in ascending order `x_0 < ... < x_m` and their kept values `y_0 ... y_m`, return the sum over `i = 0..m-1` of `(x_{i+1} - x_i) * (y_i + y_{i+1}) / 2`.
  3. With only one distinct position (`m = 0`: a single reading, or every reading at one position) the sum is empty and the result is the float `0.0`, not the int `0`.
- **Sign**: integration always runs from the lowest position to the highest. A log written in descending order of position gives the same result as an ascending one, not its negative.
- **Errors**: raises the built-in `ValueError` if any of these holds. They apply to logs of every length, so they are checked before a single reading returns `0.0`:
  - `len(points) != len(values)`
  - both lists are empty
  - any entry of `points` or `values` is NaN, `inf` or `-inf`, including a value that a later reading at the same position would replace

Checks match on the exception type only. The message text is free but should name the problem.

## Blast radius

- Deleted or rewritten: nothing
- New dependencies: nothing
- Existing tests that will change: nothing

One new source file, `src/quadlab/samples.py`. `src/quadlab/__init__.py` is unchanged, so `tests/unit/test_api.py`, which pins `quadlab.__all__ == ["trapezoid"]`, keeps passing. No builder needs to change a protected file. The checks are new files in `tests/acceptance/` and `tests/properties/`, which the existing commands already collect.

## Components

| Name | What it is | Paths | Rows | Depends on |
| --- | --- | --- | --- | --- |
| samples | Add `integrate_samples(points, values)`, the trapezoid rule for uneven, unordered readings, keeping the last value logged at a repeated position. | `src/quadlab/samples.py` | A1, A2, A3, A4, A5, A6, A7 | nothing |
