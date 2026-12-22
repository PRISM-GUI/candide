"""A program and everything it starts, ended together: a process group, or a job on Windows.

Start the program with `**OWN_GROUP`, pass it to `own_group` at once, end it with `signal_group`."""

from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import weakref

_WINDOWS = os.name == "nt"
OWN_GROUP = (
    {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if _WINDOWS else {"start_new_session": True}
)
Process = subprocess.Popen | asyncio.subprocess.Process


def signal_group(process: Process, *, kill: bool) -> None:
    """Ends a process started with OWN_GROUP, and the children it started. Windows has no polite
    way for a program without a window: both end it at once."""
    try:
        if not _WINDOWS:
            os.killpg(process.pid, signal.SIGKILL if kill else signal.SIGTERM)
        elif (job := _jobs.get(process)) is not None:
            job.end()
        else:
            process.kill()
    except (ProcessLookupError, PermissionError):
        pass  # already gone


if _WINDOWS:
    import ctypes
    from ctypes import wintypes

    _PROCESS_TERMINATE, _PROCESS_SET_QUOTA = 0x0001, 0x0100  # what joining a job needs
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    for _name, _result, *_arguments in (
        ("CreateJobObjectW", wintypes.HANDLE, wintypes.LPVOID, wintypes.LPCWSTR),
        ("OpenProcess", wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD),
        ("AssignProcessToJobObject", wintypes.BOOL, wintypes.HANDLE, wintypes.HANDLE),
        ("TerminateJobObject", wintypes.BOOL, wintypes.HANDLE, wintypes.UINT),
        ("CloseHandle", wintypes.BOOL, wintypes.HANDLE),
    ):
        _function = getattr(_kernel32, _name)
        _function.restype, _function.argtypes = _result, _arguments

    class _Job:
        """Closing it ends nothing: a program may leave a server behind on purpose, as on Linux."""

        def __init__(self, handle: int):
            self._handle = handle
            weakref.finalize(self, _kernel32.CloseHandle, handle)

        def end(self) -> None:
            _kernel32.TerminateJobObject(self._handle, 1)

    _jobs: weakref.WeakKeyDictionary[Process, _Job] = weakref.WeakKeyDictionary()

    def own_group(process: Process) -> None:
        """Right after the start: the children it starts from now on belong to its job.
        simplify: one started before this call escapes; starting suspended would close that gap."""
        opened = _kernel32.OpenProcess(_PROCESS_TERMINATE | _PROCESS_SET_QUOTA, False, process.pid)
        if not opened:
            return  # it has already ended
        try:
            job = _Job(_kernel32.CreateJobObjectW(None, None))
            if _kernel32.AssignProcessToJobObject(job._handle, opened):
                _jobs[process] = job
        finally:
            _kernel32.CloseHandle(opened)

else:

    def own_group(process: Process) -> None:
        """Nothing to do: the start made the group."""
