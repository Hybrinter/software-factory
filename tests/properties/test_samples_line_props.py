# A4
import json
import os

from hypothesis import given
from hypothesis import strategies as st

from quadlab.samples import integrate_samples

LIMIT = 1e-9

coordinate = st.floats(min_value=-10.0, max_value=10.0, allow_nan=False)


def test_linear_values():
    errors = []

    @given(
        points=st.lists(coordinate, min_size=2, max_size=30, unique=True),
        m=coordinate,
        c=coordinate,
    )
    def compare(points, m, c):
        a, b = min(points), max(points)
        exact = 0.5 * m * (b * b - a * a) + c * (b - a)
        result = integrate_samples(points, [m * x + c for x in points])
        error = abs(result - exact) / (1.0 + abs(exact))
        errors.append(error)
        assert error <= LIMIT

    try:
        compare()
    finally:
        evidence_path = os.environ.get("FACTORY_EVIDENCE")
        if evidence_path and errors:
            record = {
                "row": "A4",
                "file": "tests/properties/test_samples_line_props.py",
                "name": "largest abs(result - exact) / (1 + abs(exact))",
                "value": float(max(errors)),
                "limit": LIMIT,
                "relation": "<=",
            }
            with open(evidence_path, "a", encoding="utf-8") as evidence_file:
                evidence_file.write(json.dumps(record) + "\n")
