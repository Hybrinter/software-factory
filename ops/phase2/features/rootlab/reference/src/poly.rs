/// Evaluates the polynomial with the given coefficients, lowest power first, at `x`.
pub fn horner(coeffs: &[f64], x: f64) -> f64 {
    coeffs.iter().rev().fold(0.0, |acc, &c| acc * x + c)
}

/// The coefficients of the polynomial's derivative, lowest power first.
pub fn derivative(coeffs: &[f64]) -> Vec<f64> {
    coeffs
        .iter()
        .enumerate()
        .skip(1)
        .map(|(power, &c)| power as f64 * c)
        .collect()
}
