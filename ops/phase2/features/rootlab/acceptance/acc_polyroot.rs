//! R6: `poly_root` finds a polynomial's root inside an interval to 1e-9 in the residual.

use rootlab::{horner, poly_root, RootError};

#[test]
fn finds_the_root_of_a_cubic() {
    // x^3 - 2x - 5 has one real root, near 2.0946.
    let p = [-5.0, -2.0, 0.0, 1.0];
    let root = poly_root(&p, 2.0, 3.0, 1e-12).unwrap();
    assert!((2.0..=3.0).contains(&root), "got {root}");
    assert!(horner(&p, root).abs() <= 1e-9, "got {root}");
}

#[test]
fn stays_inside_the_interval_when_a_newton_step_would_leave_it() {
    // x^3 - 2x + 2: a Newton step from the midpoint, -1, lands on -4, outside [-3, 1].
    let p = [2.0, -2.0, 0.0, 1.0];
    let root = poly_root(&p, -3.0, 1.0, 1e-12).unwrap();
    assert!((-3.0..=1.0).contains(&root), "got {root}");
    assert!(horner(&p, root).abs() <= 1e-9, "got {root}");
}

#[test]
fn an_interval_with_no_sign_change_is_an_error() {
    assert_eq!(
        poly_root(&[1.0, 0.0, 1.0], -1.0, 1.0, 1e-12),
        Err(RootError::NoSignChange)
    );
}
