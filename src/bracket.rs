/// Widen `[a, b]` by its own width on both sides each step until `f` changes
/// sign (or is zero at an end). Returns `None` after `max_steps` steps.
pub fn bracket(f: impl Fn(f64) -> f64, a: f64, b: f64, max_steps: usize) -> Option<(f64, f64)> {
    let (mut a, mut b) = (a, b);
    let (mut fa, mut fb) = (f(a), f(b));
    let brackets = |x: f64, y: f64| x == 0.0 || y == 0.0 || (x < 0.0) != (y < 0.0);
    if brackets(fa, fb) {
        return Some((a, b));
    }
    for _ in 0..max_steps {
        let w = b - a;
        a -= w;
        b += w;
        fa = f(a);
        fb = f(b);
        if brackets(fa, fb) {
            return Some((a, b));
        }
    }
    None
}
