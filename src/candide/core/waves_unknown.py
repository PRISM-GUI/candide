"""Why waves are red from one end to the other: what nothing ever gave a value to. Pure."""

from __future__ import annotations

from collections.abc import Sequence

from candide.core.vcd import Signal, Waves

_UNKNOWN = "xu"  # Verilog's, and VHDL's for one that was never given any
_MOST_NAMED = 3


def unknown_text(waves: Waves) -> str:
    """Nothing unless the test bench itself has such a wire: a large design has some that do no harm."""
    unknown = [signal for signal in waves.signals if _is_never_known(signal)]
    outermost = min((len(signal.scope) for signal in waves.signals), default=0)
    if not any(len(signal.scope) == outermost for signal in unknown):
        return ""
    # Those deepest in the design are where it begins; the others only show it.
    names = list(dict.fromkeys(signal.name for signal in sorted(unknown, key=lambda signal: -len(signal.scope))))
    return f"{_listed(names)} never {'has' if len(names) == 1 else 'have'} a known value: a register needs a first one, or a reset"


def _is_never_known(signal: Signal) -> bool:
    values = signal.trace.values
    return signal.kind == "bits" and not signal.constant and bool(values) and all(value and not value.strip(_UNKNOWN) for value in values)


def _listed(names: Sequence[str]) -> str:
    *first, last = names[:_MOST_NAMED]
    more = len(names) - _MOST_NAMED
    if more > 0:
        return f"{', '.join([*first, last])} and {more} other{'s' if more > 1 else ''}"
    return f"{', '.join(first)} and {last}" if first else last
