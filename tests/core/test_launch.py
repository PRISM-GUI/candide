import ctypes
import os
import pathlib
import subprocess
import sys

import pytest
from tests_helpers_toolchain import until

from candide.core import launch


def test_a_folder_with_a_space_in_its_name_stays_one_word(tmp_path):
    """Windows' own `execv` joins the words without quotes."""
    told, writes = tmp_path / "told", tmp_path / "writes.py"
    writes.write_text("import os, pathlib, sys\npathlib.Path(os.environ['TOLD']).write_text(repr(sys.argv[1:]))\n")
    code = (
        "import sys\nfrom candide.core import launch\n"
        f"launch.candide_command = lambda *args: [sys.executable, {str(writes)!r}, *args]\n"
        "launch.become('my own project')\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True, timeout=30, env={**os.environ, "TOLD": str(told)})
    until(lambda: told.exists() and told.read_text() == "['my own project']")


@pytest.mark.parametrize("system", ["nt", "posix"])
def test_windows_starts_another_process_and_the_others_become_it(monkeypatch, system):
    done = []
    monkeypatch.setattr(launch, "os", type("Os", (), {"name": system, "environ": os.environ, "execv": lambda _program, argv: done.append(("execv", argv))}))
    monkeypatch.setattr(launch.subprocess, "Popen", lambda argv: done.append(("Popen", argv)))
    launch.become("a b")
    assert done == [("Popen" if system == "nt" else "execv", launch.candide_command("a b"))]


def test_the_note_of_a_project_made_here_goes_to_the_process_that_takes_its_place(monkeypatch):
    done = []
    monkeypatch.setattr(launch, "os", type("Os", (), {"name": "posix", "environ": os.environ, "execv": lambda _program, argv: done.append(argv)}))
    launch.become("made", "git failed: no first commit")
    assert done == [launch.candide_command("made", "--note", "git failed: no first commit")]


_STARTS_ONE = """
import pathlib, subprocess, sys
sys.path[:0] = {path!r}
from candide.core.launch import hide_consoles
if {hides}:
    hide_consoles()
asks = "import ctypes, sys; print(ctypes.windll.kernel32.GetConsoleWindow() != 0)"
if {helper}:
    asks = f"import subprocess; print(subprocess.run([{python!r}, '-c', {{asks!r}}], stdout=subprocess.PIPE, text=True).stdout)"
done = subprocess.run([sys.executable if {helper} else {python!r}, "-c", asks], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
pathlib.Path({said!r}).write_text(done.stdout.strip())
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' consoles")
@pytest.mark.parametrize("helper", [False, True], ids=["itself", "by a helper in Python"])
@pytest.mark.parametrize("hides", [False, True], ids=["as Windows does", "as Candide does"])
def test_a_program_started_without_a_console_opens_no_window(tmp_path, hides, helper):
    """As the installed Candide, which pythonw.exe runs."""
    base = pathlib.Path(sys.base_prefix)
    said, script = tmp_path / "said.txt", tmp_path / "starts.py"
    values = {"path": sys.path, "hides": hides, "helper": helper, "python": (base / "python.exe").as_posix(), "said": str(said)}
    script.write_text(_STARTS_ONE.format(**values))
    subprocess.run([base / "pythonw.exe", script], timeout=60, check=True, creationflags=subprocess.DETACHED_PROCESS)
    assert said.read_text() == str(not hides)


def test_elsewhere_and_from_a_terminal_programs_start_as_before():
    if os.name == "nt" and not ctypes.windll.kernel32.GetConsoleWindow():
        pytest.skip("these tests have no console")
    before = subprocess.Popen.__init__, sys.executable
    launch.hide_consoles()
    assert (subprocess.Popen.__init__, sys.executable) == before
