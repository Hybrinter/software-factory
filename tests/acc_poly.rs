//! R1: polynomials are evaluated and differentiated exactly, lowest power first.

use rootlab::{derivative, horner};

// p(x) = 2 - 3x + x^3
const P: [f64; 4] = [2.0, -3.0, 0.0, 1.0];

#[test]
fn evaluates_exactly_at_small_integers() {
    assert_eq!(horner(&P, 0.0), 2.0);
    assert_eq!(horner(&P, 1.0), 0.0);
    assert_eq!(horner(&P, 2.0), 4.0);
    assert_eq!(horner(&P, -2.0), 0.0);
}

#[test]
fn an_empty_polynomial_is_zero() {
    assert_eq!(horner(&[], 3.5), 0.0);
}

#[test]
fn differentiates_term_by_term() {
    assert_eq!(derivative(&P), vec![-3.0, 0.0, 3.0]);
    assert_eq!(derivative(&[7.0]), Vec::<f64>::new());
    assert_eq!(derivative(&[]), Vec::<f64>::new());
}
