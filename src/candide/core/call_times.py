"""How long a call of an agent's tool took, and where: waiting for the user, in line behind something else, or at work."""

from __future__ import annotations

import contextlib
import contextvars
import time
from collections.abc import Iterator
from dataclasses import dataclass

_WORTH_SAYING = 5.0  # seconds


@dataclass
class CallTimes:
    for_the_user: float = 0.0
    in_line: float = 0.0
    at_work: float = 0.0

    @property
    def total(self) -> float:
        return self.for_the_user + self.in_line + self.at_work

    def __str__(self) -> str:
        parts = ((self.for_the_user, "waiting for the user"), (self.in_line, "in line behind other work"), (self.at_work, "at work"))
        return f"{self.total:.1f} s: " + ", ".join(f"{seconds:.1f} s {what}" for seconds, what in parts if seconds >= 0.1)

    @property
    def said(self) -> str:
        """For the agent, "" when it was quick."""
        return f"(From Candide: this call took {self})" if self.total >= _WORTH_SAYING else ""


_CALL: contextvars.ContextVar[CallTimes | None] = contextvars.ContextVar("call_times", default=None)


@contextlib.contextmanager
def timed_call(asked: float) -> Iterator[CallTimes]:
    """`asked`: when the call came, by time.monotonic()."""
    times = CallTimes(in_line=time.monotonic() - asked)
    before = _CALL.set(times)
    try:
        yield times
    finally:
        _CALL.reset(before)
        times.at_work = max(0.0, time.monotonic() - asked - times.for_the_user - times.in_line)


@contextlib.contextmanager
def waiting(what: str) -> Iterator[None]:
    """Of the call that runs here, when one does: "for_the_user" or "in_line"."""
    times, began = _CALL.get(), time.monotonic()
    try:
        yield
    finally:
        if times is not None:
            setattr(times, what, getattr(times, what) + time.monotonic() - began)
