"""Adding up the rain of each season."""

from collections import defaultdict
from collections.abc import Iterable

from rainfall.readings import Reading

NAMES = ("winter", "spring", "summer", "autumn")


def season(reading: Reading) -> str:
    """The season of its month: winter is December, January and February."""
    return NAMES[(reading.day.month - 1) // 3]


def totals(readings: Iterable[Reading]) -> dict[str, float]:
    """Millimetres of rain in each season."""
    rain: dict[str, float] = defaultdict(float)
    for reading in readings:
        rain[season(reading)] += reading.rain
    return dict(rain)


def wettest(readings: Iterable[Reading]) -> str:
    rain = totals(readings)
    return max(rain, key=rain.__getitem__)


def longest_dry_spell(readings: Iterable[Reading], under: float = 0.2) -> int:
    """Days in a row with less rain than `under`."""
    longest = current = 0
    for reading in readings:
        current = current + 1 if reading.rain < under else 0
        longest = max(longest, current)
    return longest
