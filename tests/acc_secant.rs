//! R5: the secant method solves cos(x) = x to 1e-10 and reports its two failures.

use rootlab::{secant, RootError};

#[test]
fn solves_cos_x_equals_x() {
    let root = secant(|x| x.cos() - x, 0.0, 1.0, 1e-12, 50).unwrap();
    assert!((root.cos() - root).abs() <= 1e-10, "got {root}");
    assert!(root > 0.73 && root < 0.74, "got {root}");
}

#[test]
fn a_flat_secant_is_an_error() {
    assert_eq!(
        secant(|_| 1.0, 0.0, 1.0, 1e-12, 50),
        Err(RootError::ZeroDerivative)
    );
}

#[test]
fn running_out_of_iterations_is_an_error() {
    // From 0 and 1 the first two steps land on 2 and 0.8, nowhere near the root at -1.77.
    let f = |x: f64| x * x * x - 2.0 * x + 2.0;
    assert_eq!(secant(f, 0.0, 1.0, 1e-14, 2), Err(RootError::NoConvergence));
}
