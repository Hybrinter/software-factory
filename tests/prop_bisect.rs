mod common;

use common::{Rng, CASES};
use rootlab::bisect;

/// For any straight line that crosses zero inside the interval, bisection finds the crossing.
#[test]
fn finds_the_root_of_any_crossing_line() {
    let mut rng = Rng::from_env();
    for _ in 0..CASES {
        let root = rng.range(-50.0, 50.0);
        let slope = rng.range(0.1, 10.0) * if rng.unit() < 0.5 { -1.0 } else { 1.0 };
        let (a, b) = (root - rng.range(0.1, 20.0), root + rng.range(0.1, 20.0));
        let found = bisect(|x| slope * (x - root), a, b, 1e-10).unwrap();
        assert!((found - root).abs() <= 1e-9, "root {root}, found {found}");
    }
}

/// The result always lies inside the interval it was given.
#[test]
fn result_stays_inside_the_interval() {
    let mut rng = Rng::from_env();
    for _ in 0..CASES {
        let root = rng.range(-5.0, 5.0);
        let (a, b) = (root - rng.range(0.1, 3.0), root + rng.range(0.1, 3.0));
        let found = bisect(|x| (x - root).powi(3), a, b, 1e-8).unwrap();
        assert!(a <= found && found <= b);
    }
}
