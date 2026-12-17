use crate::RootError;

const MAX_STEPS: usize = 100;

/// Newton's method: finds a root of `f` given its derivative `df`, starting at `x0`.
///
/// Returns the new point once a step is no larger than `tol` in absolute value.
/// Returns `RootError::NoConvergence` after 100 steps without that, or when the
/// derivative is zero or not finite.
pub fn newton(
    f: impl Fn(f64) -> f64,
    df: impl Fn(f64) -> f64,
    x0: f64,
    tol: f64,
) -> Result<f64, RootError> {
    let mut x = x0;
    for _ in 0..MAX_STEPS {
        let d = df(x);
        if d == 0.0 || !d.is_finite() {
            return Err(RootError::NoConvergence);
        }
        let step = f(x) / d;
        let x_new = x - step;
        if step.abs() <= tol {
            return Ok(x_new);
        }
        x = x_new;
    }
    Err(RootError::NoConvergence)
}
