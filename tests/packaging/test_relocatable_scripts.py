import os
import importlib.util
import pathlib
import subprocess
import sys

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "relocatable_scripts", pathlib.Path(__file__).parents[2] / "packaging" / "relocatable_scripts.py"
)
relocatable = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(relocatable)


@pytest.mark.skipif(os.name == "nt", reason="#! scripts: the AppImage and the DMG")
def test_a_script_moved_with_its_python_still_runs(tmp_path):
    build = tmp_path / "build" / "bin"
    build.mkdir(parents=True)
    (build / "python3").symlink_to(sys.executable)
    script = build / "hello"
    script.write_text("#!/somewhere/gone/bin/python3\nprint('hello from', __name__)\n", encoding="utf-8")
    script.chmod(0o755)
    (build / "plain").write_text("#!/bin/sh\necho plain\n", encoding="utf-8")

    assert relocatable.make_relocatable(build, "python3") == ["hello"]

    moved = tmp_path / "elsewhere"
    build.parent.rename(moved)
    run = subprocess.run([str(moved / "bin" / "hello")], capture_output=True, text=True, check=True)
    assert run.stdout == "hello from __main__\n"
    assert (moved / "bin" / "plain").read_text(encoding="utf-8") == "#!/bin/sh\necho plain\n"
