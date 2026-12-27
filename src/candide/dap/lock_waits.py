"""What each thread of a paused program waits for, read from its stack: a lock (std::mutex, a POSIX one), a notification, the end of
another thread. Linux keeps in a lock which thread has it. On the session's thread: each question waits for its answer."""

from __future__ import annotations

import contextlib
import itertools
import pathlib
import re
import sys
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
# LLVM's library says nothing of its own functions: its lock is what calls them says, a guard's argument or a line of the program.
_OF_LLVM = re.compile(r"std::__1::(?:__shared_mutex_base|(?:\w+_)?mutex)::(?:try_)?lock\w*(?:\[abi:\w+\])?")
_GUARD = re.compile(r"std::__1::(?:lock_guard|\w+_lock)<.*")
_PLACE = r"([A-Za-z_][\w.\[\]]*(?:->[\w.\[\]]+)*{})"
_LOCK_CALL = re.compile(r"(?<![\w.>:])" + _PLACE.format("?") + r"(?:\.|->)(?:try_)?lock(?:_\w+)?\s*\(")
_GUARD_MADE = re.compile(r"\b(?:lock_guard|\w+_lock)\b(?:\s*<[^;(){}]*>)?\s*\w*\s*[({]\s*" + _PLACE.format("") + r"\s*[,)}]")
_OF_A_LOCK = re.compile(r"_*(?:pthread_(?:mutex|rwlock)_\w*lock|lll_lock_wait\w*|lll_mutex_lock\w*)")
_OF_A_NOTIFICATION = re.compile(r"_*pthread_cond_\w*wait\w*|std::(?:_V2::|__1::)?condition_variable(?:_any)?::.*wait.*")
_OF_AN_END = re.compile(r"_*pthread_(?:clock|timed|try)?join\w*|std::(?:__1::)?j?thread::join")
_C_CALL = re.compile(r"\bpthread_(mutex|rwlock)_\w*lock\s*\(\s*(&?\s*[A-Za-z_][\w.\[\]]*(?:->[\w.\[\]]+)*)\s*[,)]")
_C_OWNER = {"mutex": "->__data.__owner", "rwlock": "->__data.__cur_writer"}
_SYMBOL = re.compile(r"0x[0-9a-f]+ <([^<>+]+)>")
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
    if of_llvm := [index for index, name in enumerate(names) if _OF_LLVM.fullmatch(name)]:
        name, owner = _held_in_llvm(session, helper, root, frames[of_llvm[-1] + 1 :])
        return Wait(thread, "lock", name), 0 if "shared" in names[of_llvm[-1]] else owner
    for index, name in enumerate(names):
        if _OF_A_NOTIFICATION.fullmatch(name):
            return Wait(thread, "notification"), 0
        if _OF_AN_END.fullmatch(name):
            return Wait(thread, "end"), 0
        if _OF_A_LOCK.fullmatch(name) and not any(_OF_A_LOCK.fullmatch(other) for other in names[index + 1 : index + 2]):
            held = _held_in_c(session, helper, root, frames[index + 1]) if index + 1 < len(frames) else None
            return Wait(thread, "lock", held[0] if held else ""), held[1] if held else 0
    return None


def _held_in_llvm(session: DebugSession, helper: str, root: pathlib.Path, callers: tuple[Frame, ...]) -> tuple[str, int]:
    guards = list(itertools.takewhile(lambda frame: _GUARD.fullmatch(_function(frame.name)), callers))
    if guards and (owner := _owner(session, helper, guards[0].id, "__m")):
        return _named(session, helper, guards[0].id, "__m.__m_" if helper == "lldb" else "__m"), owner  # lldb's &__m is where the reference is
    if len(callers) == len(guards):
        return "", 0
    caller = callers[len(guards)]
    said = (_GUARD_MADE if guards else _LOCK_CALL).findall(_line(root, caller))
    if len(said) != 1:
        return "", 0
    return _named(session, helper, caller.id, said[0]), _owner(session, helper, caller.id, said[0])


def _held_in_c(session: DebugSession, helper: str, root: pathlib.Path, caller: Frame) -> tuple[str, int] | None:
    """The C library is made without what says its arguments: the line that called it says which lock it is."""
    calls = _C_CALL.findall(_line(root, caller))
    if len(calls) != 1:
        return None
    ((kind, lock),) = calls
    held = _held(session, helper, caller.id, f"({lock})", _C_OWNER[kind])
    return (held[0] or lock.lstrip("& "), held[1]) if held else (lock.lstrip("& "), 0)


def _line(root: pathlib.Path, frame: Frame) -> str:
    """Of the program, where it is; "" when it cannot be read."""
    if not frame.path:
        return ""
    try:
        lines = read_regular(root / frame.path, _MOST_SOURCE, allow_symlink=True).decode("utf-8", "replace").splitlines()
    except OSError:
        return ""
    return lines[frame.line] if 0 <= frame.line < len(lines) else ""


def _named(session: DebugSession, helper: str, frame: int, lock: str) -> str:
    return _name(session, helper, frame, _answer(session, frame, f"&{lock}"))


def _owner(session: DebugSession, helper: str, frame: int, lock: str) -> int:
    """The system's number of the thread that has it, 0 when it is not known: a Mac's locks do not say it."""
    if sys.platform != "linux":
        return 0
    third = f"((int *)&{lock})[2]"  # the program may not describe its members; lldb misreads this one of a reference
    ways = [third] if helper == "gdb" else [f"{lock}.__m_.__data.__owner", *([] if lock == "__m" else [third])]
    said = (_answer(session, frame, way) for way in ways)
    return next((int(each) for each in said if each.isdecimal()), 0)


def _answer(session: DebugSession, frame: int, expression: str) -> str:
    try:
        return session.evaluate(expression, frame, "hover").result(_PATIENCE).value
    except AdapterEnded:
        raise
    except Exception:  # optimised out
        return ""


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
