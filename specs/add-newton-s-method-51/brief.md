# Brief: Add Newton's method

Request #51. Kind: feature.

A new module `src/newton.rs` adds `newton(f, df, x0, tol)`, re-exported from `src/lib.rs` the same way as `bisect`. It iterates `x <- x - f(x)/df(x)`, returns the new point as soon as a step is no larger than `tol` in absolute value, and returns `RootError::NoConvergence` after 100 steps without that or when the derivative is zero or not finite.

`RootError` gets no new variant, `bisect` and its tests are untouched, and no dependency or protected file changes. The two acceptance rows are exactly the ones the request lists, in that order.

## Acceptance

Each row is something that will be true when the work is done. Approving this pull request approves the rows, their numbers and the checks that encode them. The last column is what a second model, shown only the check's code, says the check asserts.

| ID | Statement | Kind | Threshold and where it comes from | What the check asserts |
| --- | --- | --- | --- | --- |
| A1 | `newton(\|x\| x*x - 2.0, \|x\| 2.0*x, 1.0, 1e-12)` returns `Ok(r)` with `\|r - 2f64.sqrt()\| <= 1e-10`. | tolerance | absolute error <= 1e-10 (the request (row 1)) | Calls newton on f(x)=x*x-2 with derivative 2x, start 1.0 and tolerance 1e-12, unwraps the result, and asserts its absolute difference from sqrt(2) is <= 1e-10; optionally appends that error to the FACTORY_EVIDENCE file. |
| A2 | `newton(\|x\| x*x + 1.0, \|x\| 2.0*x, 0.5, 1e-12)` returns `Err(RootError::NoConvergence)`. | exact | exact (the request (row 2); every Newton step for x*x + 1 has absolute value >= 1, so it can never meet tol) | Calls newton on f(x)=x*x+1 with derivative 2x, starting point 0.5 and tolerance argument 1e-12, and asserts the returned value equals Err(RootError::NoConvergence). |

## Questions, and the defaults taken

The plan below assumes each default. Reply on this pull request to change one.

1. When `f(x0)` is already zero but `df(x0)` is zero or not finite (for example `x*x` from `x0 = 0.0`), what should be returned? Options: Err(RootError::NoConvergence), since the derivative is checked first as the request states; Ok(x0), by checking for an exact root before the derivative. **Default taken: Err(RootError::NoConvergence), since the derivative is checked first as the request states.**

## Assumptions

- "100 steps" means at most 100 Newton updates; convergence on the 100th update still returns Ok.
- The stopping test is `step.abs() <= tol` (inclusive), where step = f(x)/df(x); there is no separate test on \|f(x)\|.
- The derivative is evaluated and checked at the current point before each step, including at x0.
- `tol` is not validated; a negative or NaN `tol` simply never converges and yields NoConvergence.
- The acceptance rows are limited to the two the request specifies; quadratic convergence is the motivation and is not measured by a row.
- No property test file is required; the `props` check keeps passing on the existing `tests/prop_bisect.rs`.

## Interfaces

### Module `src/newton.rs` (new, private module `newton` declared in `src/lib.rs`)

```rust
pub fn newton(
    f: impl Fn(f64) -> f64,
    df: impl Fn(f64) -> f64,
    x0: f64,
    tol: f64,
) -> Result<f64, RootError>
```

Re-exported from the crate root by adding `mod newton;` and `pub use newton::newton;` to `src/lib.rs`, so callers write `use rootlab::{newton, RootError};`.

**Algorithm (exact):** start with `x = x0`. Repeat at most 100 times:
1. `d = df(x)`. If `d == 0.0` or `!d.is_finite()`, return `Err(RootError::NoConvergence)`.
2. `step = f(x) / d`; `x_new = x - step`.
3. If `step.abs() <= tol`, return `Ok(x_new)` (the new point, not the old one).
4. Otherwise `x = x_new`.

If 100 steps finish without step 3 succeeding, return `Err(RootError::NoConvergence)`.

**Errors:** the only error returned is `RootError::NoConvergence` (existing variant; `RootError` is unchanged: `NoSignChange`, `NoConvergence`, deriving `Debug, Clone, Copy, PartialEq, Eq`). The function does not panic. A NaN step never satisfies `<= tol`, so it does not count as convergence.

**No other public names are added.** The iteration limit of 100 is a private constant in `src/newton.rs`.

## Blast radius

- Deleted or rewritten: nothing
- New dependencies: nothing
- Existing tests that will change: nothing

No protected file needs to change. `src/lib.rs` gains two lines (`mod newton;` and `pub use newton::newton;`); `RootError` and `bisect` are unchanged. The two new acceptance files are named `tests/acc_*.rs`, so `sh tools/run-tests.sh unit acc` finds them; Cargo auto-discovers them as integration test targets, so `Cargo.toml` is untouched. The builder may add its own `tests/unit_newton.rs`.

## Components

| Name | What it is | Paths | Rows | Depends on |
| --- | --- | --- | --- | --- |
| newton | Implement `newton` in a new module and re-export it from the crate root. | `src/newton.rs`, `src/lib.rs` | A1, A2 | nothing |
