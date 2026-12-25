"""How many commits a history has over time."""

import datetime

import pytest

from candide.core.commit_times import Made, churn_text, named_time, timeline


def at(*day):
    return int(datetime.datetime(*day, 12).timestamp())


NOW = at(2026, 12, 25)


def test_a_short_history_is_told_by_days_with_the_empty_ones():
    line = timeline([at(2026, 12, 21), at(2026, 12, 23), at(2026, 12, 23)], NOW)
    assert line.unit == "day" and [period.commits for period in line.periods] == [1, 0, 2]
    assert line.periods[0].name == "2026-12-21" and line.periods[0].short == "12-21"
    end = datetime.datetime.fromtimestamp(line.periods[0].end(line.periods[1]))
    assert (end.day, end.hour, end.second) == (21, 23, 59)


def test_a_longer_one_by_weeks_and_a_long_one_by_months():
    line = timeline([at(2026, 1, 1), at(2026, 12, 23)], NOW)
    assert line.unit == "week" and line.periods[0].first == datetime.date(2025, 12, 29) and len(line.periods) == 52
    line = timeline([at(2020, 1, 31), at(2020, 3, 1), at(2026, 12, 23)], NOW)
    assert line.unit == "month" and [period.name for period in line.periods[:3]] == ["January 2020", "February 2020", "March 2020"]
    assert line.periods[0].short == "2020-01"
    assert [period.commits for period in line.periods[:3]] == [1, 0, 1]


def test_a_broken_clock_does_not_stretch_it():
    assert [period.commits for period in timeline([0, at(2026, 12, 23), at(2099, 1, 1)], NOW).periods] == [1]
    assert timeline([], NOW).periods == timeline([0], NOW).periods == ()


@pytest.mark.parametrize("text, name, last", [
    ("2025-11", "November 2025", (2025, 11, 30)), (" 2025-12 ", "December 2025", (2025, 12, 31)), ("2024-02-28", "2024-02-28", (2024, 2, 28)),
])
def test_a_day_or_a_month_is_named_by_its_date(text, name, last):
    until, said = named_time(text)
    end = datetime.datetime.fromtimestamp(until)
    assert said == name and (end.year, end.month, end.day) == last and (end.hour, end.second) == (23, 59)


@pytest.mark.parametrize("text", ["", "2025", "2025-13", "2025-02-30", "2025-11 fix", "9999-12", "0000-01", "\u0662\u0660\u0662\u0665-11"])
def test_other_words_are_searched(text):
    assert named_time(text) is None


def test_who_made_the_commits_in_a_line():
    noon = int(datetime.datetime(2024, 2, 1, 12).timestamp())
    assert churn_text([]) == ""
    assert churn_text([Made(noon, "Ann")]) == "1 commit by Ann, 2024-02-01"
    assert churn_text([Made(noon + 86400, "Bob"), Made(noon, "Ann"), Made(noon, "Bob")]) == "3 commits by Bob (2) and Ann (1), 2024-02-01 to 2024-02-02"
    many = [Made(noon, name) for name in "aabbccde"]
    assert churn_text(many) == "8 commits by a (2), b (2), c (2) and 2 others, 2024-02-01"
