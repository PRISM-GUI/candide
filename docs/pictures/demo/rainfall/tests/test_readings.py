from rainfall.readings import read


def test_the_days_come_in_order(tmp_path):
    file = tmp_path / "rain.csv"
    file.write_text("day,rain,temperature\n2025-02-02,1.0,5.5\n2025-02-01,0.0,4.0\n")

    assert [reading.day.day for reading in read(file)] == [1, 2]
