import datetime

import pytest

from rainfall.readings import Reading
from rainfall.seasons import longest_dry_spell, season, totals


def on(month: int, rain: float = 0.0) -> Reading:
    return Reading(datetime.date(2025, month, 15), rain, 12.0)


@pytest.mark.parametrize("month, name", [(1, "winter"), (4, "spring"), (7, "summer"), (10, "autumn")])
def test_the_middle_of_each_season(month, name):
    assert season(on(month)) == name


def test_december_is_in_winter():
    assert season(on(12)) == "winter"


def test_the_rain_of_a_season_adds_up():
    assert totals([on(1, 3.0), on(2, 4.5), on(7, 1.0)]) == {"winter": 7.5, "summer": 1.0}


def test_a_dry_spell_ends_with_the_rain():
    assert longest_dry_spell([on(5), on(5), on(5, 6.0), on(5)]) == 2
