"""Candide's Windows launcher: the Start menu shortcut runs it with the bundled pythonw.exe.

A shortcut cannot set environment variables, so this does what packaging/macos/launcher.sh does:
point Candide at the bundled uv and put it last on PATH, so the user's own tools win.
"""

import os
import pathlib
import runpy
import sys

APP = pathlib.Path(sys.executable).resolve().parent.parent
UV_DIR = APP / "uv"

os.environ.setdefault("CANDIDE_UV", str(UV_DIR / "uv.exe"))
os.environ["PATH"] = os.pathsep.join(filter(None, [os.environ.get("PATH"), str(UV_DIR)]))
runpy.run_module("candide", run_name="__main__", alter_sys=True)
