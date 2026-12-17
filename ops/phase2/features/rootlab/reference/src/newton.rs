use crate::RootError;

/// Finds a root of `f` by Newton's method, starting from `x0`.
///
/// Stops when a step is no longer than `tol`.
pub fn newton(
    f: impl Fn(f64) -> f64,
    df: impl Fn(f64) -> f64,
    x0: f64,
    tol: f64,
    max_iter: usize,
) -> Result<f64, RootError> {
    let mut x = x0;
    for _ in 0..max_iter {
        let fx = f(x);
        if fx == 0.0 {
            return Ok(x);
        }
        let slope = df(x);
        if slope == 0.0 {
            return Err(RootError::ZeroDerivative);
        }
        let step = fx / slope;
        x -= step;
        if step.abs() <= tol {
            return Ok(x);
        }
    }
    Err(RootError::NoConvergence)
}
