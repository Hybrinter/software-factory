//! Root of a polynomial inside an interval.

use crate::{bisect, derivative, horner, RootError};

/// Most Newton steps taken before falling back to bisection.
const MAX_NEWTON_STEPS: usize = 100;

/// Finds a root of the polynomial `coeffs` (lowest power first) between `a` and `b`.
///
/// The polynomial must change sign over the interval, otherwise
/// `RootError::NoSignChange`. Newton's method runs from the midpoint; if a step
/// would leave the interval, or Newton's method fails, it falls back to `bisect`.
/// The result is never outside the interval.
pub fn poly_root(coeffs: &[f64], a: f64, b: f64, tol: f64) -> Result<f64, RootError> {
    let (lo, hi) = if a <= b { (a, b) } else { (b, a) };
    let f = |x: f64| horner(coeffs, x);
    let (f_lo, f_hi) = (f(lo), f(hi));
    if f_lo == 0.0 {
        return Ok(lo);
    }
    if f_hi == 0.0 {
        return Ok(hi);
    }
    if (f_lo > 0.0) == (f_hi > 0.0) {
        return Err(RootError::NoSignChange);
    }
    let dcoeffs = derivative(coeffs);
    let mut x = 0.5 * (lo + hi);
    for _ in 0..MAX_NEWTON_STEPS {
        let fx = f(x);
        if fx == 0.0 {
            return Ok(x);
        }
        let d = horner(&dcoeffs, x);
        if d == 0.0 || !d.is_finite() {
            break;
        }
        let step = fx / d;
        let next = x - step;
        if !(lo..=hi).contains(&next) {
            break;
        }
        x = next;
        if step.abs() <= tol {
            return Ok(x);
        }
    }
    bisect(f, lo, hi, tol)
}
