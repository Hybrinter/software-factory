//! R3: Newton's method reaches the square root of two to 1e-10 in a handful of steps.

use std::cell::Cell;

use rootlab::newton;

#[test]
fn converges_to_the_square_root_of_two() {
    let root = newton(|x| x * x - 2.0, |x| 2.0 * x, 1.0, 1e-12, 50).unwrap();
    assert!((root - 2f64.sqrt()).abs() <= 1e-10, "got {root}");
}

#[test]
fn converges_from_the_other_side() {
    let root = newton(|x| x * x - 2.0, |x| 2.0 * x, -3.0, 1e-12, 50).unwrap();
    assert!((root + 2f64.sqrt()).abs() <= 1e-10, "got {root}");
}

#[test]
fn needs_few_evaluations() {
    let calls = Cell::new(0);
    let f = |x: f64| {
        calls.set(calls.get() + 1);
        x * x - 2.0
    };
    let root = newton(f, |x| 2.0 * x, 1.0, 1e-12, 50).unwrap();
    assert!((root - 2f64.sqrt()).abs() <= 1e-10);
    assert!(calls.get() <= 12, "f was called {} times", calls.get());
}
