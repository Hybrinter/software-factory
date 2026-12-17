# A8
import statlab.report as report
from statlab.report import drift, main, summary
from statlab.series import read_readings
from statlab.trend import bootstrap_slope_interval, fit_line


def test_drift_report(tmp_path, monkeypatch):
    monkeypatch.setattr(report, "OUTPUT", tmp_path)
    main()

    summary_path = tmp_path / "summary.md"
    drift_path = tmp_path / "drift.md"
    assert summary_path.is_file()
    assert drift_path.is_file()
    assert summary_path.read_text(encoding="utf-8") == summary()

    monkeypatch.setenv("STATLAB_SEED", "101")
    first_drift = drift()
    monkeypatch.setenv("STATLAB_SEED", "202")
    second_drift = drift()

    assert first_drift == second_drift
    assert drift_path.read_text(encoding="utf-8") == first_drift
    assert first_drift.startswith("# Calibration readings: drift\n")
    assert "seed 1729" in first_drift
    assert "2000 resamples" in first_drift

    readings = read_readings()
    line = fit_line(readings)
    interval = bootstrap_slope_interval(readings)

    excludes_zero = "excludes zero"
    includes_zero = "includes zero"
    assert first_drift.count(excludes_zero) + first_drift.count(includes_zero) == 1
    expected_zero = excludes_zero if (interval.lower > 0 or interval.upper < 0) else includes_zero
    assert expected_zero in first_drift

    passes_limit = "passes 0.5 V"
    below_limit = "does not pass 0.5 V"
    assert first_drift.count(passes_limit) + first_drift.count(below_limit) == 1
    expected_limit = passes_limit if abs(line.slope * report.YEAR_DAYS) > 0.5 else below_limit
    assert expected_limit in first_drift
