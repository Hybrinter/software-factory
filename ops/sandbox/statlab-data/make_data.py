"""Writes the synthetic reference readings used by the `statlab` sandbox.

    python ops/sandbox/statlab-data/make_data.py

The readings are made up: a level of 10 V that rises by 0.003 V a day, with normal noise
of 0.05 V, from a fixed seed. The file this writes is committed beside this script, so
the script documents where it came from; nothing runs it automatically.
"""

from __future__ import annotations

import random
from pathlib import Path

DAYS, LEVEL, DRIFT, NOISE, SEED = 240, 10.0, 0.003, 0.05, 20261217


def main() -> None:
    rng = random.Random(SEED)
    lines = ["day,reading"]
    for day in range(1, DAYS + 1):
        lines.append(f"{day},{LEVEL + DRIFT * day + rng.gauss(0.0, NOISE):.4f}")
    target = Path(__file__).parent / "data" / "reference" / "calibration.csv"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
