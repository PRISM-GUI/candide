"""The image that Run File made, run with a podman that is a fake one."""

import json
import re
import sys
import time

import pytest
from conftest import write_program
from plugins.test_fpga import new_core

from candide.core.trust import Trust
from candide.plugins import images, run

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake program is a script")

# It writes what it was given, fails the build of a Dockerfile that copies what is not there, and holds a run until it is stopped.
PODMAN = """import json, pathlib, sys, time
here = pathlib.Path(__file__).with_name
with here("asked").open("a") as asked:
    asked.write(json.dumps(sys.argv[1:]) + chr(10))
if sys.argv[1] == "build":
    if "nothere" in pathlib.Path(sys.argv[3]).read_text():
        print("STEP 2/2: COPY nothere /")
        print('Error: building at STEP "COPY nothere /": no such file or directory')
        sys.exit(125)
    if not here("silent").exists():
        said = here("id").read_text() if here("id").exists() else "sha256:" + "1a2b" * 16
        pathlib.Path(sys.argv[sys.argv.index("--iidfile") + 1]).write_text(said)
elif sys.argv[1] == "image":
    made = here("exposed").exists()
    print(here("exposed").read_text() if made else "Error: mango: image not known")
    sys.exit(0 if made else 125)
elif sys.argv[1] == "run" and here("hold").exists():
    time.sleep(60)
"""


ID = "sha256:" + "1a2b" * 16


@pytest.fixture
def bin(tmp_path, monkeypatch):
    folder = tmp_path / "bin"
    folder.mkdir()
    write_program(folder, "podman", PODMAN)
    (folder / "exposed").write_text('{"80/tcp":{}}')
    monkeypatch.setenv("PATH", str(folder))
    return folder


def opened(tmp_path, text="FROM scratch\n", trusted=True):
    root = tmp_path / "mango"
    (root / "docker").mkdir(parents=True)
    (root / "docker/Dockerfile").write_text(text)
    if trusted:
        Trust().trust(root)
    core = new_core(root)
    run.activate(core)
    images.activate(core)
    return core


def asked(bin):
    """What the fake podman was given, once for each time it ran."""
    log = bin / "asked"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def until(seen, seconds=30.0):
    """Until `seen` says it is there: the fake podman runs on threads of its own."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if seen():
            return
        time.sleep(0.02)
    raise AssertionError("it did not come")


def test_the_image_is_run_with_the_ports_it_exposes(tmp_path, bin, monkeypatch):
    monkeypatch.setattr(images, "_free", lambda _port: True)  # this computer's ports are not the test's
    (bin / "hold").write_text("")
    core = opened(tmp_path)
    try:
        assert core.commands.run("image.build", path="docker/Dockerfile") == "The image mango is made"
        running = core.builder.submit(core.commands.run, "image.run", path="docker/Dockerfile")
        until(lambda: len(asked(bin)) == 3)
        ran = asked(bin)[2]
        assert re.fullmatch(r"candide-mango-[0-9a-f]{8}", ran[3]) is not None
        assert ran[:4] == ["run", "--rm", "--name", ran[3]]
        assert ran[4:] == ["-p", "127.0.0.1:8080:80", "--pull=never", ID]
        assert "Port 80 of the image answers at http://127.0.0.1:8080" in core.output.last(run.RUN_CHANNEL)[1]
        assert core.programs.cancel_running()
        assert running.result(30) == "stopped"
    finally:
        core.close()


def test_stop_takes_the_container_away(tmp_path, bin, monkeypatch):
    """podman's client is ended by a signal, which a program that is process 1 may ignore: what is in the container is taken away."""
    monkeypatch.setattr(images, "_free", lambda _port: True)
    (bin / "hold").write_text("")
    core = opened(tmp_path)
    try:
        core.commands.run("image.build", path="docker/Dockerfile")
        running = core.builder.submit(core.commands.run, "image.run", path="docker/Dockerfile")
        until(lambda: len(asked(bin)) == 3)
        core.programs.cancel_running()
        assert running.result(30) == "stopped"
        assert asked(bin)[3] == ["rm", "-f", "--ignore", "--time=0", asked(bin)[2][3]]
    finally:
        core.close()


def test_a_run_that_ends_by_itself_takes_nothing_away(tmp_path, bin, monkeypatch):
    monkeypatch.setattr(images, "_free", lambda _port: True)
    core = opened(tmp_path)
    (bin / "exposed").write_text('{"8080-8081/tcp":{}}')
    try:
        core.commands.run("image.build", path="docker/Dockerfile")
        assert core.commands.run("image.run", path="docker/Dockerfile") == "exited with code 0"
        assert asked(bin)[2][4:] == ["-p", "127.0.0.1:8080:8080", "-p", "127.0.0.1:8081:8081", "--pull=never", ID]
        assert len(asked(bin)) == 3  # nothing else ran
        lines = core.output.last(run.RUN_CHANNEL)[1]
        assert [line for line in lines if line.startswith("Port ")] == [
            "Port 8080 of the image answers at http://127.0.0.1:8080",
            "Port 8081 of the image answers at http://127.0.0.1:8081",
        ]
    finally:
        core.close()


def test_an_image_that_is_not_made_is_not_run(tmp_path, bin):
    core = opened(tmp_path)
    try:
        assert core.commands.run("image.run", path="docker/Dockerfile") == "No image was made of docker/Dockerfile yet: Run File makes it"
        assert asked(bin) == []
    finally:
        core.close()


def test_the_user_never_runs_the_image_an_agent_made_since(tmp_path, bin, monkeypatch, as_agent):
    monkeypatch.setattr(images, "_free", lambda _port: True)
    core = opened(tmp_path)
    try:
        core.commands.run("image.build", path="docker/Dockerfile")
        (bin / "id").write_text("sha256:" + "3c4d" * 16)
        as_agent(core, "image.build", path="docker/Dockerfile")
        core.commands.run("image.run", path="docker/Dockerfile")
        assert asked(bin)[-1][0] == "run" and asked(bin)[-1][-1] == ID
    finally:
        core.close()


def test_an_image_whose_id_is_not_said_is_not_run(tmp_path, bin):
    """Its name may be that of another one by then."""
    core = opened(tmp_path)
    try:
        core.commands.run("image.build", path="docker/Dockerfile")
        (bin / "silent").write_text("")
        assert core.commands.run("image.build", path="docker/Dockerfile") == "The image mango is made"
        assert core.commands.run("image.run", path="docker/Dockerfile") == "No image was made of docker/Dockerfile yet: Run File makes it"
    finally:
        core.close()


def test_what_podman_warns_of_does_not_hide_the_ports(tmp_path, bin, monkeypatch):
    monkeypatch.setattr(images, "_free", lambda _port: True)
    (bin / "exposed").write_text('time="2026" level=warning msg="something"\n{"80/tcp":{}}')
    core = opened(tmp_path)
    try:
        core.commands.run("image.build", path="docker/Dockerfile")
        core.commands.run("image.run", path="docker/Dockerfile")
        assert "127.0.0.1:8080:80" in asked(bin)[2]
    finally:
        core.close()


def test_the_program_that_made_the_image_runs_it(tmp_path, bin, monkeypatch):
    """podman and docker each keep their own images."""
    monkeypatch.setattr(images, "_free", lambda _port: True)
    (bin / "podman").rename(bin / "docker")
    core = opened(tmp_path)
    try:
        core.commands.run("image.build", path="docker/Dockerfile")
        write_program(bin, "podman", "raise SystemExit(125)")
        assert core.commands.run("image.run", path="docker/Dockerfile") == "exited with code 0"
        assert [each[0] for each in asked(bin)] == ["build", "image", "run"]
    finally:
        core.close()


def test_nothing_is_run_in_a_folder_that_is_not_trusted(tmp_path, bin):
    core = opened(tmp_path, trusted=False)
    try:
        assert "trust the folder first" in core.commands.run("image.run", path="docker/Dockerfile")
        assert "trust the folder first" in core.commands.run("image.build", path="docker/Dockerfile")
        assert asked(bin) == []
    finally:
        core.close()


def test_an_agent_always_asks_before_it_runs_an_image(tmp_path, bin):
    core = opened(tmp_path)
    try:
        info = next(each for each in core.commands.list() if each.name == "image.run")
        assert info.mutating and info.insists({"path": "docker/Dockerfile"})
        assert asked(bin) == []  # nothing runs before the user says so
    finally:
        core.close()
