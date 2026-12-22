"""What an agent says about itself (its settings, usage, commands and plan), as Candide's events.
Pure functions over the protocol's messages."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any

from acp.schema import (
    AgentPlanUpdate,
    AvailableCommandsUpdate,
    SessionConfigOptionBoolean,
    SessionConfigSelectGroup,
    UsageUpdate,
)

from candide.agents.events import Command, Commands, Limit, Option, OptionValue, Plan, Quota, Usage

QUOTA_METHOD = "quota/status_update"  # not in the protocol library yet
_ON_OFF = (OptionValue(True, "On"), OptionValue(False, "Off"))


def options_of(config_options: list | None) -> tuple[Option, ...]:
    return tuple(_option(item) for item in config_options or [])


def _option(item) -> Option:
    if isinstance(item, SessionConfigOptionBoolean):
        return Option(item.id, item.name, item.category or "", item.current_value, _ON_OFF)
    values = []
    for entry in item.options:
        values.extend(entry.options if isinstance(entry, SessionConfigSelectGroup) else [entry])
    return Option(
        item.id,
        item.name,
        item.category or "",
        item.current_value,
        tuple(OptionValue(value.value, value.name) for value in values),
    )


def with_mode(options: tuple[Option, ...], mode: str) -> tuple[Option, ...]:
    """The agent changed its mode by itself, as when it leaves its plan mode."""
    return tuple(replace(item, value=mode) if item.category == "mode" else item for item in options)


def status_event(update: object) -> Usage | Commands | Plan | None:
    if isinstance(update, UsageUpdate):
        cost = update.cost
        return Usage(update.used, update.size, cost.amount if cost else None, cost.currency if cost else "")
    if isinstance(update, AvailableCommandsUpdate):
        return Commands(tuple(Command(item.name, item.description) for item in update.available_commands))
    if isinstance(update, AgentPlanUpdate):
        return Plan(tuple((entry.content, entry.status) for entry in update.entries))
    return None


def quota_of(message: dict[str, Any]) -> Quota | None:
    """The account's limits, from the raw message: anything unexpected in it is left out."""
    if message.get("method") != QUOTA_METHOD:
        return None
    meters = [
        (str(pool.get("label", "")), str(meter.get("label", "")), meter)
        for pool in _dicts(message.get("params"), "pools")
        for meter in _dicts(pool, "meters")
        if isinstance(meter.get("usedPercent"), (int, float))
    ]
    seen: set[str] = set()
    limits = []
    for pool_name, name, meter in meters:
        shown = pool_name if name in seen else name  # "Weekly limit", then "Opus weekly"
        seen.add(name)
        limits.append(Limit(shown, float(meter["usedPercent"]), _time(meter.get("resetsAt"))))
    return Quota(tuple(limits))


def _dicts(holder: object, key: str) -> list[dict]:
    items = holder.get(key) if isinstance(holder, dict) else None
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _time(text: object) -> float | None:
    try:
        return datetime.fromisoformat(text).timestamp()
    except (TypeError, ValueError):
        return None
