"""Whether the real gdb can run a program here: the tests that debug with it are skipped where it cannot."""

import functools
import shutil
import subprocess


@functools.cache
def gdb_runs_programs() -> bool:
    """False without gdb, in a container that forbids ptrace, and on a Mac with an Apple processor, where gdb reads a
    program but cannot start it ("Don't know how to run"): Candide never offers it there (languages._is_gdb_on_a_mac)."""
    gdb, true = shutil.which("gdb"), shutil.which("true")
    if gdb is None or true is None:
        return False
    try:
        run = subprocess.run([gdb, "-nx", "-batch", "-ex", "run", true], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "exited normally" in run.stdout + run.stderr
