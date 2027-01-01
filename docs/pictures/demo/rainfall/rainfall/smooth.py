"""Averages over the days around each one."""

from collections.abc import Sequence


def running_mean(values: Sequence[float], width: int) -> list[float]:
    """The mean of the `width` values around each one."""
    half = width // 2
    return [_mean(values[max(0, at - half) : at + half + 1]) for at in range(len(values))]


def _mean(values: Sequence[float]) -> float:
    total = 0.0
    for value in values:
        total += value
    return total / len(values)
