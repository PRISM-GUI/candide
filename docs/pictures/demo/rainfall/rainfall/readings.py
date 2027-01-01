"""Reading the gauge's file."""

import csv
import datetime
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Reading:
    day: datetime.date
    rain: float  # in millimetres
    temperature: float  # in degrees Celsius


def read(path: Path) -> list[Reading]:
    """Every day of the file, the oldest first."""
    with open(path, newline="", encoding="utf-8") as file:
        rows = [_reading(row) for row in csv.DictReader(file)]
    return sorted(rows, key=lambda reading: reading.day)


def _reading(row: dict[str, str]) -> Reading:
    return Reading(datetime.date.fromisoformat(row["day"]), float(row["rain"]), float(row["temperature"]))
