# A4
import json
import os

from hypothesis import given
from hypothesis import strategies as st

from quadlab.average import average

LIMIT = 1e-9

coefficient = st.floats(min_value=-100.0, max_value=100.0, allow_nan=False)


def test_linear_function():
    errors = []

    @given(
        m=coefficient,
        c=coefficient,
        a=coefficient,
        width=st.floats(min_value=0.01, max_value=50.0),
        n=st.integers(min_value=1, max_value=64),
    )
    def compare(m, c, a, width, n):
        b = a + width
        exact = m * (a + b) / 2 + c

        def line(x):
            return m * x + c

        forward = abs(average(line, a, b, n) - exact) / (1.0 + abs(exact))
        backward = abs(average(line, b, a, n) - exact) / (1.0 + abs(exact))
        errors.extend([forward, backward])
        assert forward <= LIMIT
        assert backward <= LIMIT

    try:
        compare()
    finally:
        evidence_path = os.environ.get("FACTORY_EVIDENCE")
        if evidence_path and errors:
            record = {
                "row": "A4",
                "file": "tests/properties/test_average_line_props.py",
                "name": "largest abs(result - exact) / (1 + abs(exact))",
                "value": float(max(errors)),
                "limit": LIMIT,
                "relation": "<=",
            }
            with open(evidence_path, "a", encoding="utf-8") as evidence_file:
                evidence_file.write(json.dumps(record) + "\n")
