use crate::RootError;

/// Finds a root of `f` by the secant method, starting from `x0` and `x1`.
///
/// Stops when a step is no longer than `tol`.
pub fn secant(
    f: impl Fn(f64) -> f64,
    x0: f64,
    x1: f64,
    tol: f64,
    max_iter: usize,
) -> Result<f64, RootError> {
    let (mut a, mut b) = (x0, x1);
    let (mut fa, mut fb) = (f(a), f(b));
    for _ in 0..max_iter {
        if fb == 0.0 {
            return Ok(b);
        }
        if fa == fb {
            return Err(RootError::ZeroDerivative);
        }
        let next = b - fb * (b - a) / (fb - fa);
        let step = (next - b).abs();
        a = b;
        fa = fb;
        b = next;
        fb = f(b);
        if step <= tol {
            return Ok(b);
        }
    }
    Err(RootError::NoConvergence)
}
