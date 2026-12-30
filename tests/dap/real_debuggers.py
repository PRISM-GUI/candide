"""A small program stopped in the real gdb or lldb."""

import contextlib
import shutil
import subprocess

import pytest
from tests_helpers_gdb import gdb_runs_programs

from candide.core.breakpoints import Breakpoints
from candide.core.debugger import DebugState
from candide.dap.session import DebugSession
from test_dap_session import wait_for

_COMMANDS = {"gdb": ["gdb", "--quiet", "-nx", "--interpreter=dap"], "lldb": ["lldb-dap"]}
_COMPILERS = {"a.cpp": ["g++", "-std=c++20"], "a.f90": ["gfortran"]}
LIBCXX = ["clang++", "-std=c++20", "-stdlib=libc++", "-fstandalone-debug"]  # the library of a Mac


@contextlib.contextmanager
def stopped_in(folder, source, line, debugger="gdb", optimized="-O0", name="a.cpp", compiler=None):
    """Its session and what it said, stopped at a line (from 0)."""
    argv, compiler = _COMMANDS[debugger], compiler or _COMPILERS[name]
    for needed in (argv[0], compiler[0]):
        if not shutil.which(needed):
            pytest.skip(f"needs {needed}")
    if debugger == "gdb" and not gdb_runs_programs():
        pytest.skip("gdb cannot run a program here")
    (folder / name).write_text(source)
    done = subprocess.run([*compiler, "-g", optimized, name, "-o", "a"], cwd=folder, capture_output=True, text=True)
    if done.returncode and compiler is LIBCXX:
        pytest.skip("needs libc++")
    assert done.returncode == 0, done.stderr
    breakpoints, states, output = Breakpoints(), [DebugState()], []
    breakpoints.toggle(name, line)
    launch = {"request": "launch", "program": str(folder / "a"), **({"disableASLR": False} if debugger == "lldb" else {})}
    session = DebugSession(argv, folder, None, launch, breakpoints, folder, states.append, output.extend, helper=debugger)
    session.start()
    try:
        wait_for(lambda: states[-1].status in ("paused", "ended"), 60)
        if states[-1].status == "ended":
            pytest.skip(f"no program can be debugged here: {states[-1].text}")
        yield session, states
    finally:
        session.stop()
