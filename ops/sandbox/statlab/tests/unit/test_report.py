from statlab.report import summary


def test_the_summary_states_each_statistic_once():
    text = summary()
    assert text.startswith("# Calibration readings: summary\n")
    assert "240 readings, from day 1 to day 240." in text
    for name in ("Mean", "Median", "Sample variance", "Smallest", "Largest"):
        assert text.count(f"| {name} |") == 1
