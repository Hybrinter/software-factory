//! R4: Newton's method reports a zero derivative and a spent iteration limit as errors.

use rootlab::{newton, RootError};

#[test]
fn a_zero_derivative_is_an_error() {
    assert_eq!(
        newton(|x| x * x + 1.0, |x| 2.0 * x, 0.0, 1e-12, 50),
        Err(RootError::ZeroDerivative)
    );
}

#[test]
fn running_out_of_iterations_is_an_error() {
    // For the cube root, each Newton step lands at minus twice the last point.
    let f = |x: f64| x.cbrt();
    let df = |x: f64| 1.0 / (3.0 * x.cbrt().powi(2));
    assert_eq!(newton(f, df, 1.0, 1e-12, 30), Err(RootError::NoConvergence));
}
