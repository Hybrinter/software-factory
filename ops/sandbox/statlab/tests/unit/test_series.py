from statlab.series import REFERENCE, read_readings


def test_the_reference_readings_are_read_in_order():
    readings = read_readings()
    assert len(readings) == 240
    days = [day for day, _volts in readings]
    assert days == sorted(days) and days[0] == 1.0 and days[-1] == 240.0
    assert all(9.0 < volts < 12.0 for _day, volts in readings)


def test_readings_come_from_the_reference_directory():
    assert REFERENCE.as_posix() == "data/reference/calibration.csv"


def test_a_file_of_readings_is_parsed(tmp_path):
    path = tmp_path / "r.csv"
    path.write_text("day,reading\n1,10.5\n2,10.25\n", encoding="utf-8")
    assert read_readings(path) == [(1.0, 10.5), (2.0, 10.25)]
