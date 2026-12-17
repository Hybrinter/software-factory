# Brief: more quadrature rules

Add four quadrature rules beside the trapezoid rule, and one entry point that picks a
rule by name. Each rule is a function in its own module under `src/quadlab/`, written
in the style of `trapezoid.py`: plain Python, no dependencies, a docstring, type hints.

## Interfaces

- `quadlab.simpson.simpson(f, a, b, n)`: the composite Simpson rule with `n` equal
  panels. `n` must be even and at least 2; anything else raises `ValueError`.
- `quadlab.midpoint.midpoint(f, a, b, n)`: the composite midpoint rule. It evaluates
  `f` once per panel, at the panel's midpoint. `n` below 1 raises `ValueError`.
- `quadlab.gauss.gauss2(f, a, b, n)`: composite two-point Gauss-Legendre quadrature.
  It evaluates `f` twice per panel, strictly inside the panel. `n` below 1 raises
  `ValueError`.
- `quadlab.adaptive.adaptive_simpson(f, a, b, tol, max_depth=50)`: adaptive Simpson
  quadrature. It compares one Simpson panel with its two halves and halves a panel
  again only while that difference is too large for the panel's share of `tol`, so a
  smooth stretch costs few evaluations and a narrow peak gets most of them. `tol` at
  or below zero raises `ValueError`.
- `quadlab.integrate(f, a, b, *, rule="simpson", n=100)`, defined in
  `src/quadlab/api.py`: calls the rule named `trapezoid`, `midpoint`, `simpson` or
  `gauss2` with `n` panels. Any other name raises `ValueError`. The package's
  `__all__` lists exactly `adaptive_simpson`, `gauss2`, `integrate`, `midpoint`,
  `simpson` and `trapezoid`, and each is importable from `quadlab`.

## Acceptance

| ID | Statement | Kind | Threshold | What the check asserts |
| --- | --- | --- | --- | --- |
| A1 | Simpson's rule integrates cubics exactly and rejects an odd or empty panel count | exact | 1e-12 relative | A cubic over [0, 2] with 2, 4 and 10 panels equals -4/3; 0, 1, 3 and 7 panels raise |
| A2 | Simpson's rule is fourth-order accurate | convergence | observed order at least 3.9 | The order between successive doublings from 8 to 64 panels on sin over [0, pi] |
| A3 | The midpoint rule is exact for straight lines and samples only panel midpoints | exact | 1e-12 relative | 4x - 1 over [-1, 3] with 1, 3 and 8 panels equals 12; four panels on [0, 1] sample 0.125, 0.375, 0.625, 0.875; zero panels raise |
| A4 | Two-point Gauss-Legendre is exact for cubics with two evaluations per panel | exact | 1e-12 relative | A cubic over [0, 2] with 1, 2 and 5 panels equals -4/3; five panels make ten evaluations, all strictly inside the interval; zero panels raise |
| A5 | Adaptive Simpson meets its tolerance and refines only where it has to | tolerance | error at most 1e-6 for tol 1e-8 | A narrow peak over [0, 1] is integrated to 1e-6 in at most 20000 evaluations, more than half of them within 0.2 of the peak; a cubic costs at most 9 evaluations; a tolerance of zero raises |
| A6 | The package exports every rule and `integrate` dispatches on the rule's name | exact | exact | `__all__` holds the six names; `integrate` returns exactly what each named rule returns; Simpson is the default; an unknown name raises |

## Blast radius

`tests/unit/test_api.py` changes: it asserts the old list of public names, and the `api` component updates it to the new list. Nothing is deleted.

## Components

| Name | Paths | Rows | Depends on |
| --- | --- | --- | --- |
| simpson | `src/quadlab/simpson.py` | A1, A2 | nothing |
| midpoint | `src/quadlab/midpoint.py` | A3 | nothing |
| gauss | `src/quadlab/gauss.py` | A4 | nothing |
| adaptive | `src/quadlab/adaptive.py` | A5 | simpson |
| api | `src/quadlab/__init__.py`, `src/quadlab/api.py` | A6 | simpson, midpoint, gauss, adaptive |
