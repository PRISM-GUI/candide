"""What the Agents panel shows under its prompt: which of the agent's options go where, and the
line with its usage. Pure functions, no window."""

from __future__ import annotations

import time

from candide.agents.events import Option, Quota, Usage

# The options with a menu of their own under the prompt, by category; OTHERS has the rest.
CATEGORIES = ("model", "thought_level", "mode")
OTHERS = "others"
_DAY = 86400
_LONG = 15  # a menu does not scroll: longer lists are searched instead
# What choosing a label does: set (option id, value), or pick one of an option's values in a list.
Sets = dict[str, tuple[str, str | bool] | Option]


def own_option(options: tuple[Option, ...], category: str) -> Option | None:
    return next((option for option in options if option.category == category and option.values), None)


def value_names(option: Option) -> dict[str, str | bool]:
    """The values by the name shown; two with the same name also show their value."""
    names = [value.name for value in option.values]
    return {
        value.name if names.count(value.name) == 1 else f"{value.name} ({value.value})": value.value
        for value in option.values
    }


def current_name(option: Option) -> str | None:
    return next((name for name, value in value_names(option).items() if value == option.value), None)


def _switch(option: Option) -> tuple[str | bool, str | bool] | None:
    """(on, off) of an option that is only that."""
    by_name = {value.name.lower(): value.value for value in option.values}
    return (by_name["on"], by_name["off"]) if set(by_name) == {"on", "off"} else None


def menus_of(options: tuple[Option, ...]) -> dict[str, tuple[list[dict], Sets]]:
    """Each menu's items, and what its labels set. An option the agent doesn't have: no items."""
    own = {category: own_option(options, category) for category in CATEGORIES}
    others = [option for option in options if option.values and option not in own.values()]
    return {
        **{category: _values_menu(option) if option else ([], {}) for category, option in own.items()},
        OTHERS: _others_menu(others),
    }


def _values_menu(option: Option, prefix: str = "") -> tuple[list[dict], Sets]:
    names = value_names(option).items()
    if len(names) > _LONG:
        now, search = prefix + (current_name(option) or "?"), f"{prefix}choose from {len(names)}\u2026"
        items = [{"text": now, "checked": True}, {"text": search[0].upper() + search[1:]}]
        return items, {items[1]["text"]: option}
    return (
        [{"text": prefix + name, "checked": value == option.value} for name, value in names],
        {prefix + name: (option.id, value) for name, value in names},
    )


def _others_menu(options: list[Option]) -> tuple[list[dict], Sets]:
    """A check item for a switch, a submenu for the others."""
    items: list[dict] = []
    sets: Sets = {}
    for option in options:
        if (switch := _switch(option)) is not None:
            on, off = switch
            items.append({"text": option.name, "checked": option.value == on})
            sets[option.name] = (option.id, off if option.value == on else on)
        else:  # a menu reports a choice by its label alone: it names the option too
            rows, chosen = _values_menu(option, f"{option.name}: ")
            items.append({"text": option.name, "items": rows})
            sets.update(chosen)
    return items, sets


def options_text(options: tuple[Option, ...]) -> str:
    """The model, effort and mode in use."""
    shown = [option for category in CATEGORIES if (option := own_option(options, category))]
    return " · ".join(name for option in shown if (name := current_name(option)))


def _tokens(count: int) -> str:
    if count < 1000:
        return str(count)
    if count < 999_500:
        return f"{count / 1000:.0f}k"
    return f"{count / 1_000_000:.1f}".removesuffix(".0") + "M"


def _money(cost: float, currency: str) -> str:
    return f"${cost:.2f}" if currency == "USD" else f"{cost:.2f} {currency}"


def _reset(at: float, now: float) -> str:
    return time.strftime("%H:%M" if at - now < _DAY else "%a %H:%M", time.localtime(at))


def usage_text(usage: Usage | None, quota: Quota | None, now: float) -> str:
    parts = []
    if usage is not None and usage.size:
        parts.append(f"{_tokens(usage.used)} of {_tokens(usage.size)} tokens ({usage.used / usage.size:.0%})")
    if usage is not None and usage.cost:
        parts.append(_money(usage.cost, usage.currency))
    for limit in quota.limits if quota is not None else ():
        reset = f", resets {_reset(limit.resets_at, now)}" if limit.resets_at and limit.resets_at > now else ""
        parts.append(f"{limit.label} {limit.used_percent:.0f}%{reset}")
    return " · ".join(parts)
