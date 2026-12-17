// A2
use rootlab::{newton, RootError};

#[test]
fn check() {
    assert_eq!(
        newton(|x| x * x + 1.0, |x| 2.0 * x, 0.5, 1e-12),
        Err(RootError::NoConvergence)
    );
}
