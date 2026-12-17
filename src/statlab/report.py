"""Writes the reports under `reports/` from the reference readings.

Run as `python -m statlab.report`. Every number in a report is computed here, each time.
"""

from __future__ import annotations

from pathlib import Path

from statlab.describe import mean, median, variance
from statlab.series import read_readings

OUTPUT = Path("reports")


def summary() -> str:
    readings = [volts for _day, volts in read_readings()]
    days = [day for day, _volts in read_readings()]
    return "\n".join([
        "# Calibration readings: summary",
        "",
        f"{len(readings)} readings, from day {days[0]:.0f} to day {days[-1]:.0f}.",
        "",
        "| Statistic | Volts |",
        "| --- | --- |",
        f"| Mean | {mean(readings):.6f} |",
        f"| Median | {median(readings):.6f} |",
        f"| Sample variance | {variance(readings):.6e} |",
        f"| Smallest | {min(readings):.6f} |",
        f"| Largest | {max(readings):.6f} |",
        "",
    ])


def main() -> None:
    OUTPUT.mkdir(exist_ok=True)
    (OUTPUT / "summary.md").write_text(summary(), encoding="utf-8")


if __name__ == "__main__":
    main()
