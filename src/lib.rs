//! Small root-finding routines.

mod bisect;
mod bracket;
mod newton;
mod poly;
mod polyroot;
mod secant;

pub use bisect::bisect;
pub use bracket::bracket;
pub use newton::newton;
pub use poly::{derivative, horner};
pub use polyroot::poly_root;
pub use secant::secant;

/// Why a root could not be found.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RootError {
    /// The function has the same sign at both ends of the interval.
    NoSignChange,
    /// The iteration limit was reached before the tolerance was met.
    NoConvergence,
    /// The derivative was zero, so no step could be taken.
    ZeroDerivative,
}
