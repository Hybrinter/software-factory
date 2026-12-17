# Brief: more root finders

Add polynomial helpers, an interval finder, two open root-finding methods and a
polynomial root finder beside `bisect`. Each is one function, or two, in its own
module under `src/`, declared in `src/lib.rs` and re-exported from the crate root the
way `bisect` is. No dependencies. Every component edits `src/lib.rs` to add its module
and its exports, and nothing else there except where this brief says so.

## Interfaces

- `horner(coeffs: &[f64], x: f64) -> f64` and `derivative(coeffs: &[f64]) -> Vec<f64>`
  in `src/poly.rs`. Coefficients are lowest power first, so `[2.0, -3.0, 0.0, 1.0]` is
  `2 - 3x + x^3`. An empty slice is the zero polynomial. The derivative of a constant
  or of the zero polynomial is an empty vector.
- `bracket(f: impl Fn(f64) -> f64, a: f64, b: f64, max_steps: usize) -> Option<(f64, f64)>`
  in `src/bracket.rs`. If `f` already changes sign over `[a, b]`, or is zero at an end,
  it returns `Some((a, b))`. Otherwise each step adds the interval's own width on both
  sides and looks again, evaluating `f` only at the two new ends. It returns `None` if
  `f` still has one sign after `max_steps` steps.
- `newton(f, df, x0: f64, tol: f64, max_iter: usize) -> Result<f64, RootError>` in
  `src/newton.rs`, where `f` and `df` are `impl Fn(f64) -> f64`. It stops when a step
  is no longer than `tol`. A zero derivative returns `Err(RootError::ZeroDerivative)`,
  a new variant this component adds to `RootError`. Using up `max_iter` steps returns
  `Err(RootError::NoConvergence)`.
- `secant(f, x0: f64, x1: f64, tol: f64, max_iter: usize) -> Result<f64, RootError>` in
  `src/secant.rs`. It stops when a step is no longer than `tol`. Two points with equal
  function values return `Err(RootError::ZeroDerivative)`. Using up `max_iter` steps
  returns `Err(RootError::NoConvergence)`.
- `poly_root(coeffs: &[f64], a: f64, b: f64, tol: f64) -> Result<f64, RootError>` in
  `src/polyroot.rs`. The polynomial must change sign between `a` and `b`, otherwise
  `Err(RootError::NoSignChange)`. It uses Newton's method from the midpoint and never
  returns a point outside the interval: when a step would leave it, it falls back to
  `bisect`.

## Acceptance

| ID | Statement | Kind | Threshold | What the check asserts |
| --- | --- | --- | --- | --- |
| R1 | Polynomials are evaluated and differentiated exactly, lowest power first | exact | exact | `2 - 3x + x^3` at 0, 1, 2 and -2 gives 2, 0, 4 and 0; its derivative is `[-3, 0, 3]`; the empty polynomial is zero |
| R2 | `bracket` widens an interval until the function changes sign, or gives up | exact | exact | A bracketing interval comes back unchanged; `x - 10` from [0, 1] ends with a bracket around 10; no sign change gives `None`; at most two evaluations a step |
| R3 | Newton's method reaches the square root of two | tolerance | 1e-10 absolute | From 1 and from -3 it lands within 1e-10 of the root, with at most 12 evaluations of `f` from 1 |
| R4 | Newton's method reports a zero derivative and a spent iteration limit | exact | exact | `x^2 + 1` from 0 gives `ZeroDerivative`; the cube root from 1 gives `NoConvergence` after 30 steps |
| R5 | The secant method solves cos(x) = x and reports its two failures | tolerance | residual at most 1e-10 | From 0 and 1 the result has residual below 1e-10; a constant function gives `ZeroDerivative`; two steps on a hard cubic give `NoConvergence` |
| R6 | `poly_root` finds a polynomial's root inside an interval | tolerance | residual at most 1e-9 | Two cubics, one where a Newton step leaves the interval: the result is inside the interval with residual below 1e-9; no sign change gives `NoSignChange` |

## Blast radius

Nothing existing changes and nothing is deleted.

## Components

| Name | Paths | Rows | Depends on |
| --- | --- | --- | --- |
| poly | `src/poly.rs`, `src/lib.rs` | R1 | nothing |
| bracket | `src/bracket.rs`, `src/lib.rs` | R2 | nothing |
| newton | `src/newton.rs`, `src/lib.rs` | R3, R4 | nothing |
| secant | `src/secant.rs`, `src/lib.rs` | R5 | newton |
| polyroot | `src/polyroot.rs`, `src/lib.rs` | R6 | poly, newton |
