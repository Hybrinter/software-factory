"""Reading the bench's reference readings."""

from __future__ import annotations

import csv
from pathlib import Path

REFERENCE = Path("data/reference/calibration.csv")


def read_readings(path: Path = REFERENCE) -> list[tuple[float, float]]:
    """The readings as (day, volts) pairs, in the order of the file."""
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ValueError(f"{path} holds no readings")
    return [(float(row["day"]), float(row["reading"])) for row in rows]
