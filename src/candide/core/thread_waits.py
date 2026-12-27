"""What the threads of a paused program wait for, and whether some of them wait for each other for ever."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from candide.core.debugger import ThreadInfo


@dataclass(frozen=True)
class Wait:
    thread: int
    of: Literal["lock", "notification", "end"]  # of another thread, for the last
    name: str = ""  # of the lock, when the debugger knows it
    holder: int | None = None  # the thread that has the lock


def names_of(threads: Sequence[ThreadInfo]) -> dict[int, str]:
    """Of each thread: its own, with its number in the list when others have the same (each has that of the program, unless it says another)."""
    alike = Counter(thread.name for thread in threads)
    return {thread.id: thread.name if alike[thread.name] == 1 else f"{thread.name} #{number}" for number, thread in enumerate(threads, 1)}


def circle(waits: Iterable[Wait]) -> tuple[int, ...]:
    """The threads of a deadlock: each waits for a lock the next one has, the last for one of the first. Empty when there is none."""
    held_by = {wait.thread: wait.holder for wait in waits if wait.holder is not None}
    for first in held_by:
        path = [first]
        while (following := held_by.get(path[-1])) is not None and following not in path:
            path.append(following)
        if following == first:
            return tuple(path)
    return ()


def said_of(wait: Wait, name_of: Callable[[int], str]) -> str:
    if wait.of == "notification":
        return "waits for a notification"
    if wait.of == "end":
        return "waits for a thread to end"
    lock = wait.name or "a lock"
    if wait.holder is None:
        return f"waits for {lock}"
    return f"waits for {lock}, which it has itself" if wait.holder == wait.thread else f"waits for {lock}, which {name_of(wait.holder)} has"


def said_of_circle(threads: tuple[int, ...], waits: Iterable[Wait], name_of: Callable[[int], str]) -> str:
    """ "Deadlock: …", or "" without one."""
    if not threads:
        return ""
    of = {wait.thread: wait for wait in waits}
    if len(threads) == 1:
        return f"Deadlock: {name_of(threads[0])} waits for {of[threads[0]].name or 'a lock'}, which it has itself"
    return (
        "Deadlock: " + ", ".join(f"{name_of(thread)} waits for {of[thread].name or 'a lock'}" for thread in threads) + ": each is had by the next one"
    )
