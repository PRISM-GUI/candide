from rainfall.smooth import running_mean


def test_a_flat_line_stays_flat():
    assert running_mean([2.0] * 9, 3) == [2.0] * 9


def test_a_peak_is_spread_over_its_neighbours():
    assert running_mean([0.0, 0.0, 3.0, 0.0, 0.0], 3) == [0.0, 1.0, 1.0, 1.0, 0.0]
