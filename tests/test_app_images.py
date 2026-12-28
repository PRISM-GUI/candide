"""The image that Run File made of a Dockerfile: one line offers to run it, and its button runs it in the Run panel."""

import json
import sys
import time

import prism
import pytest
from conftest import write_program

from candide.app import build_window
from candide.core.commands import CALLER
from candide.core.core import open_workspace
from candide.core.refused import is_refused
from candide.core.trust import Trust
from candide.plugins import images
from candide.plugins.run import RUN_CHANNEL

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
    print('{"80/tcp":{}}')
elif sys.argv[1] == "run" and here("hold").exists():
    time.sleep(60)
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    bin = tmp_path / "bin"
    bin.mkdir()
    write_program(bin, "podman", PODMAN)
    monkeypatch.setenv("PATH", str(bin))
    monkeypatch.setattr(images, "_free", lambda _port: True)  # this computer's ports are not the test's
    root = tmp_path / "mango"
    (root / "docker").mkdir(parents=True)
    (root / "docker/Dockerfile").write_text("FROM scratch\n")
    Trust().trust(root)
    return root, bin


@pytest.fixture
def window(project):
    window = build_window(open_workspace(project[0]))
    try:
        with prism.headless(window, timeout=30) as app:
            yield window, app, project[1]
    finally:
        window.close()


def asked(bin):
    """What the fake podman was given, once for each time it ran."""
    log = bin / "asked"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def offered(window) -> str:
    """What the line above the files says, or nothing."""
    return window.of_text.value if window.of_there.value else ""


def made(window) -> None:
    """Run File on the Dockerfile, as the window runs it."""
    window._post(lambda: window._run_command("run.file", worker=window.core.builder, path="docker/Dockerfile"))


def test_a_made_image_is_offered_to_be_run(window):
    window, app, _bin = window
    made(window)
    app.wait_until(lambda: window.of_there.value, 30)
    assert window.of_text.value == "The image mango is made: run it?"
    assert window.of_yes.text == "Run It"


def test_run_it_runs_it_in_the_run_panel_and_says_where_its_port_answers(window):
    window, app, bin = window
    (bin / "hold").write_text("")
    made(window)
    app.wait_until(lambda: window.of_there.value, 30)
    window.of_yes.value += 1
    app.wait_until(lambda: len(asked(bin)) == 3, 30)
    assert asked(bin)[2][0] == "run"
    app.wait_until(lambda: "Port 80 of the image answers at http://127.0.0.1:8080" in window.core.output.last(RUN_CHANNEL)[1], 30)
    window.core.commands.run("run.stop")
    app.wait_until(lambda: window.core.output.last(RUN_CHANNEL)[2] == "stopped", 30)


def test_a_build_that_failed_offers_nothing(window, project):
    window, app, _bin = window
    root, bin = project
    (root / "docker/Dockerfile").write_text("FROM scratch\nCOPY nothere /\n")
    made(window)
    app.wait_until(lambda: len(asked(bin)) == 1, 30)
    assert "is made" not in offered(window)


def test_an_agent_that_asks_the_window_to_run_a_file_stays_an_agent(window, as_agent):
    window, app, _bin = window
    callers = []
    window.core.makers["dockerfile"] = lambda path: callers.append(CALLER.get()) or "made"
    window._post(lambda: window._open("docker/Dockerfile"))
    app.wait_until(lambda: window.current_path == "docker/Dockerfile", 10)
    as_agent(window.core, "window.run_file")
    app.wait_until(lambda: callers, 10)
    assert callers == [1]


def test_an_agent_that_makes_an_image_is_offered_nothing(window, as_agent):
    window, app, bin = window
    as_agent(window.core, "run.file", path="docker/Dockerfile")
    app.wait_until(lambda: len(asked(bin)) == 2, 30)
    time.sleep(0.5)  # the window ran what was posted meanwhile
    assert "is made" not in offered(window)


def test_a_refusal_is_kept_for_that_dockerfile(window, project):
    root = project[0]
    window, app, _bin = window
    made(window)
    app.wait_until(lambda: window.of_there.value, 30)
    window.of_no.value += 1
    app.wait_until(lambda: not window.of_there.value, 30)
    assert is_refused(root, "image.run:docker/Dockerfile")
    made(window)
    app.wait_until(lambda: window.status.value == "The image mango is made", 30)
    assert "is made" not in offered(window)
