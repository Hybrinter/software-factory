/// Widens `[a, b]` until `f` changes sign over it.
///
/// Each step adds the interval's own width on both sides. Returns the interval, or
/// `None` if `f` still has one sign after `max_steps` steps.
pub fn bracket(f: impl Fn(f64) -> f64, a: f64, b: f64, max_steps: usize) -> Option<(f64, f64)> {
    let (mut lo, mut hi) = (a, b);
    let (mut f_lo, mut f_hi) = (f(lo), f(hi));
    for step in 0..=max_steps {
        if f_lo == 0.0 || f_hi == 0.0 || (f_lo > 0.0) != (f_hi > 0.0) {
            return Some((lo, hi));
        }
        if step == max_steps {
            break;
        }
        let width = hi - lo;
        lo -= width;
        hi += width;
        f_lo = f(lo);
        f_hi = f(hi);
    }
    None
}
