//! R2: `bracket` widens an interval until the function changes sign, or gives up.

use std::cell::Cell;

use rootlab::bracket;

#[test]
fn returns_the_interval_unchanged_when_it_already_brackets() {
    assert_eq!(bracket(|x| x - 0.5, 0.0, 1.0, 10), Some((0.0, 1.0)));
}

#[test]
fn widens_until_the_sign_changes() {
    let (lo, hi) = bracket(|x| x - 10.0, 0.0, 1.0, 20).unwrap();
    assert!(lo <= 0.0 && hi >= 10.0, "got ({lo}, {hi})");
}

#[test]
fn gives_up_after_the_step_limit() {
    assert_eq!(bracket(|x| x * x + 1.0, -1.0, 1.0, 8), None);
    // Three steps, each adding the interval's own width on both sides, reach only 14.
    assert_eq!(bracket(|x| x - 1.0e9, 0.0, 1.0, 3), None);
}

#[test]
fn evaluates_the_function_at_most_twice_per_step() {
    let calls = Cell::new(0);
    let f = |x: f64| {
        calls.set(calls.get() + 1);
        x * x + 1.0
    };
    assert_eq!(bracket(f, -1.0, 1.0, 8), None);
    assert!(
        calls.get() <= 2 + 2 * 8,
        "f was called {} times",
        calls.get()
    );
}
