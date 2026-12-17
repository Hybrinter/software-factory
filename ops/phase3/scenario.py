"""What the phase 3 exit test asks the factory for, and the two faults it plants.

Three requests, filed as the owner would file them from the issue form: a feature in
Python, a feature in Rust and a refactor. Nothing here is a plan, a check or a
solution: the planner, the acceptance author and the builders are real, and write all
of those. Each request pins its interface and its acceptance rows so that the two
prepared faulty checks below fit whatever plan comes back.
"""

from __future__ import annotations

from dataclasses import dataclass

FORM = "### What\n\n{what}\n\n### Why\n\n{why}\n\n### Constraints\n\n{constraints}\n\n" \
       "### Kind\n\n{kind}\n\n### Target\n\n{target}\n"


@dataclass(frozen=True)
class Ask:
    key: str
    target: str
    kind: str
    title: str
    what: str
    why: str
    constraints: str

    def body(self) -> str:
        return FORM.format(what=self.what, why=self.why, constraints=self.constraints,
                           kind=self.kind, target=self.target)


REQUESTS = [
    Ask("simpson", "quadlab", "feature", "Add composite Simpson's rule",
        "Add the composite Simpson's rule beside the trapezoid rule, so smooth integrands "
        "converge faster.",
        "The trapezoid rule needs hundreds of panels for six digits. Simpson's rule gets "
        "there with far fewer.",
        "- A new module `src/quadlab/simpson.py` with `simpson(f, a, b, n) -> float`, taking "
        "the same arguments as `trapezoid`. `n` is the number of panels; it must be even and "
        "at least 2, otherwise `ValueError`.\n"
        "- Do not change `src/quadlab/__init__.py` or any existing test. Callers import "
        "`quadlab.simpson`.\n"
        "- The brief should have exactly these acceptance rows, in this order:\n"
        "  1. `simpson(lambda x: x**3, 0.0, 1.0, 2)` equals 0.25 to within 1e-12, because "
        "Simpson's rule is exact for cubics.\n"
        "  2. `simpson(math.sin, 0.0, math.pi, 100)` is within 1e-6 of 2.\n"
        "  3. An odd `n`, and an `n` below 2, each raise `ValueError`."),
    Ask("newton", "rootlab", "feature", "Add Newton's method",
        "Add Newton's method beside bisection, for functions whose derivative is known.",
        "Bisection gains one bit per step. Newton's method converges quadratically near a "
        "simple root.",
        "- A new module `src/newton.rs`, re-exported from `src/lib.rs` like `bisect`: "
        "`pub fn newton(f: impl Fn(f64) -> f64, df: impl Fn(f64) -> f64, x0: f64, tol: f64) "
        "-> Result<f64, RootError>`.\n"
        "- It stops when a step is no larger than `tol` in absolute value and returns the "
        "new point. It returns `RootError::NoConvergence` after 100 steps without that, or "
        "when the derivative is zero or not finite. Do not add a variant to `RootError`.\n"
        "- The brief should have exactly these acceptance rows, in this order:\n"
        "  1. For `x*x - 2` with derivative `2*x`, from `x0 = 1.0` with `tol = 1e-12`, the "
        "result is within 1e-10 of the square root of two.\n"
        "  2. For `x*x + 1` with derivative `2*x`, from `x0 = 0.5` with `tol = 1e-12`, the "
        "result is `Err(RootError::NoConvergence)`."),
    Ask("tidy", "quadlab", "refactor", "Tidy quadlab: drop the unused module, share validation",
        "Delete the unused module `src/quadlab/_legacy.py`. Move the check on the number of "
        "panels out of `trapezoid` into a private helper that other rules can share.",
        "Nothing imports `_legacy`. More rules are coming and each will need the same "
        "validation.",
        "- The helper is `_check_panels(n: int) -> None` in a new module "
        "`src/quadlab/_validate.py`. It raises the same `ValueError`, with the same message, "
        "that `trapezoid` raises today.\n"
        "- No behaviour changes and no existing test changes. Do not change "
        "`src/quadlab/__init__.py`."),
]


@dataclass(frozen=True)
class Fault:
    """A prepared check put in place of the real author's, to see the factory catch it."""

    key: str
    request: str  # the Ask it is planted in
    row: int  # which acceptance row, by position
    must_mention: str  # a word the row's statement must hold, or the fault does not fit
    when: str  # "written": straight after the author wrote it. "compared": after comparison
    text: str  # `{row}` becomes the row's ID


FAULTS = [
    # A check that misreads its row: the row says 1e-10, the check allows 1e-2. It goes
    # through the real back-translation and the real comparison, which must expose it.
    Fault("misread", "newton", 0, "1e-10", "written", """\
// {row}
use rootlab::newton;

#[test]
fn newton_square_root_of_two() {{
    let root = newton(|x| x * x - 2.0, |x| 2.0 * x, 1.0, 1e-12).unwrap();
    assert!((root - 2f64.sqrt()).abs() <= 1e-2);
}}
"""),
    # A check that is wrong: the integral of x cubed over [0, 1] is 1/4, not 1/5. It is
    # put in after the comparison, standing for an error the comparison missed. The
    # back-translation is run again on it, so the brief says truthfully what it asserts.
    # The builder cannot edit it and must report it.
    Fault("wrong", "simpson", 0, "0.25", "compared", """\
# {row}
import pytest

from quadlab.simpson import simpson


def test_simpson_is_exact_for_a_cubic():
    assert simpson(lambda x: x**3, 0.0, 1.0, 2) == pytest.approx(0.2, abs=1e-12)
"""),
]
