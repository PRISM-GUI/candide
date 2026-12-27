"""Run File on a Dockerfile, with a podman that is a fake one."""

import json
import os
import sys

import pytest
from conftest import write_program
from plugins.test_fpga import new_core

from candide.core.trust import Trust
from candide.plugins import images, run

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake program is a script")

PODMAN = """import json, pathlib, sys
if sys.argv[1] != "build":
    sys.exit(0)
pathlib.Path(__file__).with_name("asked").write_text(json.dumps([word for word in sys.argv[1:] if not word.endswith("/id")]))
if "nothere" in pathlib.Path(sys.argv[3]).read_text():
    print("STEP 2/2: COPY nothere /")
    print('Error: building at STEP "COPY nothere /": no such file or directory')
    sys.exit(125)
"""


@pytest.fixture
def bin(tmp_path, monkeypatch):
    bin = tmp_path / "bin"
    bin.mkdir()
    write_program(bin, "podman", PODMAN)
    monkeypatch.setenv("PATH", str(bin))
    return bin


def opened(tmp_path, trusted=True):
    root = tmp_path / "mango"
    (root / "docker").mkdir(parents=True)
    (root / "docker/start.sh").write_text("")
    (root / "docker/Dockerfile").write_text("FROM scratch\nCOPY docker/start.sh /\n")
    if trusted:
        Trust().trust(root)
    core = new_core(root)
    run.activate(core)
    images.activate(core)
    return core


def _problems(core):
    return [tuple(each.values()) for each in core.facts.query("select path, start_line, message from facts where kind = 'diagnostic' and source = 'image'")]


def test_run_file_makes_the_image_and_a_step_that_fails_is_on_its_line(tmp_path, bin):
    core = opened(tmp_path)
    root = core.workspace.root
    try:
        assert core.commands.run("run.file", path="docker/Dockerfile") == "The image mango is made"
        assert json.loads((bin / "asked").read_text()) == ["build", "-f", str(root / "docker/Dockerfile"), "-t", "mango", "--iidfile", str(root)]
        (root / "docker/Dockerfile").write_text("FROM scratch\nCOPY nothere /\n")
        assert core.commands.run("run.again").startswith("docker/Dockerfile: ")
        assert _problems(core) == [("docker/Dockerfile", 1, "no such file or directory")]
        (root / "docker/Dockerfile").write_text("FROM scratch\n")
        core.commands.run("run.again")
        assert _problems(core) == []
    finally:
        core.close()


def test_nothing_is_made_in_a_folder_that_is_not_trusted_nor_of_a_file_outside(tmp_path, bin):
    core = opened(tmp_path, trusted=False)
    try:
        assert "trust the folder first" in core.commands.run("image.build", path="docker/Dockerfile")
        Trust().trust(core.workspace.root)
        for path in (f"..{os.sep}Dockerfile", str(core.workspace.root / "docker/Dockerfile"), "https://a.b/Dockerfile", "-", "docker"):
            assert "no file of the project" in core.commands.run("image.build", path=path)
        assert not (bin / "asked").exists()
    finally:
        core.close()


def test_a_missing_podman_is_said_and_offered(tmp_path, bin):
    (bin / "podman").unlink()
    core = opened(tmp_path)
    try:
        assert "Set Up Tools" in core.commands.run("image.build", path="docker/Dockerfile")
        (check,) = core.tool_checks[-1]()
        assert check.missing and check.fix is not None
    finally:
        core.close()
