import os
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
