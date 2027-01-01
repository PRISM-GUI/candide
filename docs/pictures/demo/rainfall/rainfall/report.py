"""What the year was like, in a few lines."""

from pathlib import Path

from rainfall.readings import read
from rainfall.seasons import longest_dry_spell, totals, wettest
from rainfall.smooth import running_mean

DATA = Path(__file__).parent.parent / "data" / "rain.csv"


def report(path: Path) -> str:
    readings = read(path)
    lines = [f"{name:<8}{rain:7.1f} mm" for name, rain in totals(readings).items()]
    lines.append(f"The wettest season: {wettest(readings)}")
    lines.append(f"The longest dry spell: {longest_dry_spell(readings)} days")
    return "\n".join(lines)


def trend(path: Path, years: int) -> list[float]:
    """The mean temperature around each day, for that many years like this one."""
    temperatures = [reading.temperature for reading in read(path)] * years
    return running_mean(temperatures, 91)


if __name__ == "__main__":
    print(report(DATA))
    print(f"The warmest day of the trend: {max(trend(DATA, 1500)):.1f} degrees")
