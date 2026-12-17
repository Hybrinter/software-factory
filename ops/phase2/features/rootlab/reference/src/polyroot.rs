use crate::{bisect, derivative, horner, RootError};

const NEWTON_STEPS: usize = 50;

/// Finds a root of the polynomial `coeffs` (lowest power first) between `a` and `b`.
///
/// Uses Newton's method from the midpoint and falls back to bisection when a step
/// would leave the interval. The polynomial must change sign over the interval.
pub fn poly_root(coeffs: &[f64], a: f64, b: f64, tol: f64) -> Result<f64, RootError> {
    let (lo, hi) = if a <= b { (a, b) } else { (b, a) };
    let p = |x: f64| horner(coeffs, x);
    let (p_lo, p_hi) = (p(lo), p(hi));
    if p_lo == 0.0 {
        return Ok(lo);
    }
    if p_hi == 0.0 {
        return Ok(hi);
    }
    if (p_lo > 0.0) == (p_hi > 0.0) {
        return Err(RootError::NoSignChange);
    }
    let slope = derivative(coeffs);
    let mut x = 0.5 * (lo + hi);
    for _ in 0..NEWTON_STEPS {
        let px = p(x);
        if px == 0.0 {
            return Ok(x);
        }
        let d = horner(&slope, x);
        if d == 0.0 {
            break;
        }
        let next = x - px / d;
        if !(lo..=hi).contains(&next) {
            break;
        }
        let step = (next - x).abs();
        x = next;
        if step <= tol {
            return Ok(x);
        }
    }
    bisect(p, lo, hi, tol)
}
