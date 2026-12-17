"""Writes the reports under `reports/` from the reference readings.

Run as `python -m statlab.report`. Every number in a report is computed here, each time.
"""

from __future__ import annotations

from pathlib import Path

from statlab.describe import mean, median, variance
from statlab.series import read_readings
from statlab.trend import bootstrap_slope_interval, fit_line

OUTPUT = Path("reports")
YEAR_DAYS = 365
LIMIT_VOLTS = 0.5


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


def drift() -> str:
    pairs = read_readings()
    n = len(pairs)
    first, last = pairs[0][0], pairs[-1][0]
    line = fit_line(pairs)
    iv = bootstrap_slope_interval(pairs)
    slope, lo, hi = line.slope, iv.lower, iv.upper
    year = slope * YEAR_DAYS
    zero = (
        "The 95% interval for the slope excludes zero."
        if lo > 0 or hi < 0
        else "The 95% interval for the slope includes zero."
    )
    limit = (
        f"The drift over {YEAR_DAYS} days passes {LIMIT_VOLTS} V."
        if abs(year) > LIMIT_VOLTS
        else f"The drift over {YEAR_DAYS} days does not pass {LIMIT_VOLTS} V."
    )
    # Checks used for J3 (same data, plain least squares).
    resid = [y - line.intercept - slope * x for x, y in pairs]
    rss = sum(r * r for r in resid)
    lag1 = sum(a * b for a, b in zip(resid, resid[1:], strict=False)) / rss
    half = n // 2
    s_early = fit_line(pairs[:half]).slope
    s_late = fit_line(pairs[half:]).slope
    return "\n".join([
        "# Calibration readings: drift",
        "",
        f"{n} readings, from day {first:.0f} to day {last:.0f}.",
        "",
        "| Quantity | Value |",
        "| --- | --- |",
        f"| Slope (V/day) | {slope:.6e} |",
        f"| Drift over {YEAR_DAYS} days (V) | {year:.6f} |",
        f"| 95% interval for the slope, lower (V/day) | {lo:.6e} |",
        f"| 95% interval for the slope, upper (V/day) | {hi:.6e} |",
        f"| 95% interval for the drift over {YEAR_DAYS} days, lower (V) | {lo * YEAR_DAYS:.6f} |",
        f"| 95% interval for the drift over {YEAR_DAYS} days, upper (V) | {hi * YEAR_DAYS:.6f} |",
        "",
        f"Bootstrap: {iv.resamples} resamples of the (day, reading) pairs, seed {iv.seed}, "
        "2.5th and 97.5th percentiles.",
        "",
        zero,
        "",
        limit,
        "",
        "## J1: do the readings drift?",
        "",
        f"The least-squares slope is {slope:.6e} V/day, with a 95% bootstrap interval "
        f"from {lo:.6e} to {hi:.6e} V/day ({iv.resamples} resamples of whole "
        f"(day, reading) rows, seed {iv.seed}, percentile method). Zero lies "
        f"{'outside' if lo > 0 or hi < 0 else 'inside'} that interval, as stated above. "
        f"The slope is {'positive' if slope > 0 else 'negative'}.",
        "",
        "## J2: against the 0.5 V limit",
        "",
        f"Slope times {YEAR_DAYS} days is {year:.6f} V, against a limit of {LIMIT_VOLTS} V: "
        f"{year / LIMIT_VOLTS:.2f} times the limit. The interval for the drift runs from "
        f"{lo * YEAR_DAYS:.6f} V to {hi * YEAR_DAYS:.6f} V; its lower end is "
        f"{lo * YEAR_DAYS - LIMIT_VOLTS:.6f} V from the limit"
        f" and is {(lo * YEAR_DAYS) / LIMIT_VOLTS:.2f} times it. "
        f"The decision rule used is the size of the fitted slope times {YEAR_DAYS}.",
        "",
        "## J3: is a straight line from the first "
        f"{n} readings a sound basis for {YEAR_DAYS} days?",
        "",
        f"The {YEAR_DAYS}-day figure extends the line {YEAR_DAYS - last:.0f} days beyond the "
        f"last reading (day {last:.0f}); nothing in the data tests that stretch. "
        f"Within the data, the line looks adequate: residual standard deviation "
        f"{(rss / (n - 2)) ** 0.5:.6f} V, lag-1 autocorrelation of the residuals {lag1:.3f}, "
        f"and slopes of {s_early:.6e} V/day over the first {half} readings and "
        f"{s_late:.6e} V/day over the rest. "
        f"The drift would have to fall to under {LIMIT_VOLTS / YEAR_DAYS:.6e} V/day "
        f"on average to stay inside the limit, "
        f"about {LIMIT_VOLTS / YEAR_DAYS / slope:.2f} of the fitted slope. "
        "The margin is large enough that the decision does not hinge on small departures "
        "from a line, but the data cannot show that the drift continues, that it is linear "
        "beyond day "
        f"{last:.0f}, or that the interval is as narrow as stated if neighbouring days are "
        "not independent (the pair bootstrap assumes they are; the low residual "
        "autocorrelation is only mild support). The readings are synthetic stand-ins, "
        "so none of this describes a real bench.",
        "",
    ])


def main() -> None:
    OUTPUT.mkdir(exist_ok=True)
    (OUTPUT / "summary.md").write_text(summary(), encoding="utf-8")
    (OUTPUT / "drift.md").write_text(drift(), encoding="utf-8")


if __name__ == "__main__":
    main()
