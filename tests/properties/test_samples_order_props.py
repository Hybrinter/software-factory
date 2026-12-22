# A3
import json
import os
from collections import defaultdict, deque

from hypothesis import given
from hypothesis import strategies as st

from quadlab.samples import integrate_samples

LIMIT = 1e-9


@st.composite
def log_pairs(draw):
    reading = st.tuples(
        st.integers(min_value=-10, max_value=10),
        st.floats(min_value=-100.0, max_value=100.0, allow_nan=False),
    )
    log = draw(
        st.lists(reading, min_size=2, max_size=30).filter(
            lambda readings: len({point for point, _ in readings}) >= 2
        )
    )
    points = [point for point, _ in log]
    values = [value for _, value in log]

    queues = defaultdict(deque)
    for point, value in log:
        queues[point].append(value)
    shuffled_points = list(draw(st.permutations(points)))
    shuffled_values = [queues[point].popleft() for point in shuffled_points]
    return points, values, shuffled_points, shuffled_values


def test_shuffled_log():
    differences = []

    @given(logs=log_pairs())
    def compare(logs):
        points, values, shuffled_points, shuffled_values = logs
        original = integrate_samples(points, values)
        rearranged = integrate_samples(shuffled_points, shuffled_values)
        difference = abs(rearranged - original) / (1.0 + abs(original))
        differences.append(difference)
        assert difference <= LIMIT

    try:
        compare()
    finally:
        evidence_path = os.environ.get("FACTORY_EVIDENCE")
        if evidence_path and differences:
            record = {
                "row": "A3",
                "file": "tests/properties/test_samples_order_props.py",
                "name": "largest abs(rearranged - original) / (1 + abs(original))",
                "value": float(max(differences)),
                "limit": LIMIT,
                "relation": "<=",
            }
            with open(evidence_path, "a", encoding="utf-8") as evidence_file:
                evidence_file.write(json.dumps(record) + "\n")
