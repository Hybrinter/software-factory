# Decisions: Average of a function over a range

### D2: A2: an empty range (`a` equals `b`) returns `f(a)` instead of raising a `ValueError`; a bad `n` is still an error there.

The owner wrote:

> An empty range should not be an error. If a equals b, return f(a).

| Row | Before | After | What the new check asserts |
| --- | --- | --- | --- |
| A2 | An empty range raises a `ValueError` that says so: with f(x) = x and n = 4, the calls with (a, b) = (0.0, 0.0), (1.5, 1.5) and (2, 2.0) each raise `ValueError` with a message containing `range is empty`. (threshold: exact: ValueError with `range is empty` in its message for each of the three calls) | An empty range is not an error: if a equals b, the result is f(a) as a Python float. With f(x) = x**2 + 1 and n = 4, the calls with (a, b) = (0.0, 0.0), (1.5, 1.5) and (2, 2.0) return 1.0, 3.25 and 5.0. A bad `n` is still rejected there: with the same f and a = b = 1.5, n = 0 and n = -1 each raise `ValueError` with a message containing `n must be at least 1`. (threshold: exact: result == expected for each of the three calls (expected 1.0, 3.25 and 5.0), and each result is a Python float; ValueError with `n must be at least 1` in its message for n = 0 and n = -1) | Asserts average(x**2+1, a, b, 4) for (0.0, 0.0), (1.5, 1.5), (2, 2.0) equals [1.0, 3.25, 5.0] as floats, and for (1.5, 1.5) with n in [0, -1] raises ValueError matching "n must be at least 1". |

The interfaces change too: see the brief.

- Built again, after having merged: `average`

Taken by the owner's approval of the pull request that added this entry.
