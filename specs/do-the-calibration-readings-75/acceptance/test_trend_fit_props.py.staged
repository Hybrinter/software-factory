# A2
import json
import os
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from statlab.trend import fit_line

SCALAR = st.floats(min_value=-1000.0, max_value=1000.0, allow_nan=False, allow_infinity=False)


@st.composite
def _cases(draw):
    pairs = draw(
        st.lists(
            st.tuples(st.integers(min_value=0, max_value=1000), SCALAR),
            min_size=2,
            max_size=40,
            unique_by=lambda pair: pair[0],
        )
    )
    c = draw(SCALAR)
    k = draw(SCALAR)
    reordered = draw(st.permutations(pairs))
    return pairs, c, k, reordered


def _record_evidence(row: str, name: str, value: float, limit: float, relation: str) -> None:
    path = os.environ.get("FACTORY_EVIDENCE")
    if not path:
        return
    record = {"row": row, "name": name, "value": value, "limit": limit, "relation": relation}
    with Path(path).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")


def test_fit_line_properties():
    worst: float | None = None

    @given(_cases())
    def check(case):
        nonlocal worst
        pairs, c, k, reordered = case
        base = fit_line(pairs)
        shifted = fit_line([(day, reading + c) for day, reading in pairs])
        scaled = fit_line([(day, reading * k) for day, reading in pairs])
        permuted = fit_line(reordered)

        comparisons = [
            (shifted.slope, base.slope),
            (shifted.intercept, base.intercept + c),
            (scaled.slope, base.slope * k),
            (scaled.intercept, base.intercept * k),
            (permuted.slope, base.slope),
            (permuted.intercept, base.intercept),
        ]
        for actual, expected in comparisons:
            scaled_diff = abs(actual - expected) / (1.0 + abs(expected))
            worst = scaled_diff if worst is None else max(worst, scaled_diff)

        for actual, expected in comparisons:
            assert abs(actual - expected) <= 1e-6 * (1.0 + abs(expected))

    try:
        check()
    finally:
        if worst is not None:
            _record_evidence("A2", "largest scaled difference", worst, 1e-6, "<=")
