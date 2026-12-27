"""What each thread of a paused program waits for, read from its stack: a lock (std::mutex, a POSIX one), a notification, the end of
another thread. Linux keeps in a lock which thread has it. On the session's thread: each question waits for its answer."""

from __future__ import annotations

import contextlib
import pathlib
import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from candide.core.debugger import Frame, ThreadInfo
from candide.core.files import read_regular
from candide.core.thread_waits import Wait
from candide.dap.connection import AdapterEnded

if TYPE_CHECKING:
    from candide.dap.session import DebugSession

_PATIENCE = 20.0
_MOST_THREADS = 64
_FIRST_FRAMES = 12  # the wait is on top of the stack: the C library's own functions are a few
_MOST_SOURCE = 4_000_000  # bytes
# The function that waits, without its arguments: what leads to its lock there, and where in it the thread that has it is kept.
_LOCKS = {
    "__gthread_mutex_lock": ("__mutex", "->__data.__owner"),
    "std::mutex::lock": ("this", "->_M_mutex.__data.__owner"),
    "std::recursive_mutex::lock": ("this", "->_M_mutex.__data.__owner"),
    "std::__glibcxx_rwlock_rdlock": ("__rwlock", "->__data.__cur_writer"),
    "std::__glibcxx_rwlock_wrlock": ("__rwlock", "->__data.__cur_writer"),
}
_OF_A_LOCK = re.compile(r"_*(?:pthread_(?:mutex|rwlock)_\w*lock|lll_lock_wait\w*|lll_mutex_lock\w*)")
_OF_A_NOTIFICATION = re.compile(r"_*pthread_cond_\w*wait\w*|std::(?:_V2::|__1::)?condition_variable(?:_any)?::.*wait.*")
_OF_AN_END = re.compile(r"_*pthread_(?:clock|timed|try)?join\w*|std::(?:__1::)?j?thread::join")
_C_CALL = re.compile(r"\bpthread_(mutex|rwlock)_\w*lock\s*\(\s*(&?\s*[A-Za-z_][\w.\[\]]*(?:->[\w.\[\]]+)*)\s*[,)]")
_C_OWNER = {"mutex": "->__data.__owner", "rwlock": "->__data.__cur_writer"}
_SYMBOL = re.compile(r"<([^<>+]+)>")
_LLDB_SYMBOL = re.compile(r"Summary: (?:[^`\n]*`)?([^\n+]+)$", re.MULTILINE)
_ADDRESS = re.compile(r"0x[0-9a-fA-F]+")
_LISTED = re.compile(r"^[* ]+(\d+)\s.*\(LWP (\d+)\)", re.MULTILINE)


def read(session: DebugSession, helper: str, root: pathlib.Path, threads: tuple[ThreadInfo, ...], is_wanted: Callable[[], bool]) -> tuple[Wait, ...]:
    """Those of the threads that wait for something; fewer when the program went on meanwhile (`is_wanted`)."""
    stopped = [thread.id for thread in threads if thread.stopped][:_MOST_THREADS]
    stacks = [(thread, session.frames(thread)) for thread in stopped]
    found: list[tuple[Wait, int]] = []
    for thread, asked in stacks:
        if not is_wanted():
            return ()
        with contextlib.suppress(Exception):  # one thread's stack cannot be read
            if (wait := _wait_of(session, helper, root, thread, asked.result(_PATIENCE)[:_FIRST_FRAMES])) is not None:
                found.append(wait)
    known = _threads_by_system_id(session, helper, stacks[0][1].result(_PATIENCE)[0].id, stopped) if any(owner for _wait, owner in found) else {}
    return tuple(Wait(wait.thread, wait.of, wait.name, known.get(owner)) for wait, owner in found)


def _wait_of(session: DebugSession, helper: str, root: pathlib.Path, thread: int, frames: tuple[Frame, ...]) -> tuple[Wait, int] | None:
    """What it waits for, and the system's number of the thread that has the lock: 0 when that is not known."""
    names = [_function(frame.name) for frame in frames]
    for frame, name in zip(frames, names):
        if name in _LOCKS:
            lock, owner = _LOCKS[name]
            if (held := _held(session, helper, frame.id, lock, owner)) is not None:
                return Wait(thread, "lock", held[0]), held[1]
    for index, name in enumerate(names):
        if _OF_A_NOTIFICATION.fullmatch(name):
            return Wait(thread, "notification"), 0
        if _OF_AN_END.fullmatch(name):
            return Wait(thread, "end"), 0
        if _OF_A_LOCK.fullmatch(name) and not any(_OF_A_LOCK.fullmatch(other) for other in names[index + 1 : index + 2]):
            held = _held_in_c(session, helper, root, frames[index + 1]) if index + 1 < len(frames) else None
            return Wait(thread, "lock", held[0] if held else ""), held[1] if held else 0
    return None


def _held_in_c(session: DebugSession, helper: str, root: pathlib.Path, caller: Frame) -> tuple[str, int] | None:
    """The C library is made without what says its arguments: the line that called it says which lock it is."""
    if not caller.path:
        return None
    try:
        lines = read_regular(root / caller.path, _MOST_SOURCE, allow_symlink=True).decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    calls = _C_CALL.findall(lines[caller.line]) if 0 <= caller.line < len(lines) else []
    if len(calls) != 1:
        return None
    ((kind, lock),) = calls
    held = _held(session, helper, caller.id, f"({lock})", _C_OWNER[kind])
    return (held[0] or lock.lstrip("& "), held[1]) if held else (lock.lstrip("& "), 0)


def _held(session: DebugSession, helper: str, frame: int, lock: str, owner: str) -> tuple[str, int] | None:
    """The name of a lock, "" for one that is not a variable of the whole program, and the system's number of the thread that has it."""
    try:
        number = int(session.evaluate(lock + owner, frame, "hover").result(_PATIENCE).value)
    except AdapterEnded:
        raise
    except Exception:  # optimised out, or another C library
        return None
    return _name(session, helper, frame, session.evaluate(lock, frame, "hover").result(_PATIENCE).value), max(number, 0)


def _name(session: DebugSession, helper: str, frame: int, pointer: str) -> str:
    """gdb says it with the address, lldb when it is asked."""
    if helper == "lldb" and (address := _ADDRESS.search(pointer)):
        said = session.evaluate(f"`image lookup --address {address[0]}", frame, "repl").result(_PATIENCE).value
        named = _LLDB_SYMBOL.search(said)
    else:
        named = _SYMBOL.search(pointer)
    return named[1].strip() if named else ""


def _threads_by_system_id(session: DebugSession, helper: str, frame: int, threads: list[int]) -> dict[int, int]:
    """lldb numbers the threads as the system does, gdb in its own way."""
    if helper != "gdb":
        return {thread: thread for thread in threads}
    listed = session.evaluate("info threads", frame, "repl").result(_PATIENCE).value
    return {int(system): int(number) for number, system in _LISTED.findall(listed)}


def _function(name: str) -> str:
    """ "std::mutex::lock(this=0x1)" is `std::mutex::lock`, "pthread_mutex_lock@@GLIBC_2.2.5" is `pthread_mutex_lock`."""
    return re.split(r"[(@]", name, maxsplit=1)[0].strip()
