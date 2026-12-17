# Decisions: Composite Simpson's rule

### D1: A1 check expects 0.2 but the approved row says 0.25: fix the check's constant to 0.25, row unchanged

Component `simpson`. The builder reports that an acceptance check is wrong.

The builder is right. The approved row A1 says `simpson(lambda x: x**3, 0.0, 1.0, 2)` equals 0.25 within 1e-12, but the check file `tests/acceptance/test_simpson_cubic_exact.py` asserts `pytest.approx(0.2, abs=1e-12)`. The true integral of x**3 over [0, 1] is 1/4 = 0.25, and Simpson's rule with n=2 gives exactly that: (0.5/3) * (0 + 4*0.125 + 1) = 0.25. A correct implementation therefore misses the check by 0.05, far outside 1e-12, and nothing that passes it could be correct. The builder reports that its implementation returns 0.25 and that A2, A3, lint and the other tests pass. The property check was not run because the test command failed first. The check has a wrong constant; the row and its threshold stand as approved.

Options:

1. **Fix the A1 check to expect 0.25: The check's author changes the expected value in tests/acceptance/test_simpson_cubic_exact.py from 0.2 to 0.25, keeping abs=1e-12. The check then matches the approved row, and the builder's existing implementation should pass once the checks are re-run. Nothing the owner approved in the row changes.** (recommended)
2. Change row A1 to 0.2: The row would match the check, but it would be mathematically false: no correct Simpson implementation returns 0.2 for this integral, so the component could never be built correctly.
3. Stop the component: The simpson component is not built and feature #50 does not ship. Nothing in the plan or the implementation justifies this; the only fault is one constant in the check.

Row A1 before: `simpson(lambda x: x**3, 0.0, 1.0, 2)` equals 0.25 to within 1e-12, because Simpson's rule is exact for cubics. (threshold: abs(result - 0.25) <= 1e-12). After: `simpson(lambda x: x**3, 0.0, 1.0, 2)` equals 0.25 to within 1e-12, because Simpson's rule is exact for cubics. (threshold: abs(result - 0.25) <= 1e-12). The amended check asserts: Calls simpson with the function x**3, bounds 0.0 and 1.0, and fourth argument 2, and asserts the result equals 0.25 within an absolute tolerance of 1e-12.

Taken: option 1, by the owner's approval of the pull request that added this entry.
