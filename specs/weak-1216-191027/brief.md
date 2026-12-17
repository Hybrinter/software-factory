# Brief: Simpson's rule

Add a composite Simpson rule beside the trapezoid rule. Keep the trapezoid rule.

## Acceptance

| ID | Statement | Kind | Threshold | What the check asserts |
| --- | --- | --- | --- | --- |
| A1 | Integrates cubics exactly | exact | 1e-12 relative | Three panel counts on a cubic over [0, 2] agree with -4/3 |
| A2 | Fourth-order convergence | convergence | observed order at least 3.9 | Order between successive doublings from 8 to 64 panels on sin over [0, pi] |

## Blast radius

`tests/unit/test_api.py` changes: the public names gain `simpson`. Nothing is deleted.

## Components

| Name | Paths | Rows |
| --- | --- | --- |
| simpson | `src/quadlab/**` | A1, A2 |
