"""The programs here do what PRISM does with PRISM_SCREENSHOT."""

import json
import pathlib
import threading

import pytest

from conftest import write_program

from candide.core.core import open_workspace
from candide.plugins import window_pictures
from candide.plugins.build_model import BuildModel, Target
from candide.plugins.meson_jobs import RunResult
from candide.plugins.window_pictures import COMMAND, NO_PICTURE

DRAWS = """\
import os, sys
print("drawing", *sys.argv[1:])
with open(os.environ["PRISM_SCREENSHOT"], "wb") as file:
    file.write(b"a picture")
"""


@pytest.fixture
def core(tmp_path):
    core = open_workspace(tmp_path)
    yield core
    core.close()


def _drawn(core, program="app.py"):
    return core.commands.run(COMMAND, program=program)


def test_a_file_draws_its_window_with_the_arguments_kept_for_it(core, tmp_path):
    (tmp_path / "app.py").write_text(DRAWS)
    core.commands.run("run.set_options", program="app.py", arguments="--big")
    made = _drawn(core)
    picture = pathlib.Path(made["picture"])
    assert made["said"] == "drawing --big" and picture.read_bytes() == b"a picture"
    assert picture.is_relative_to(tmp_path / ".candide") and picture.name == "app.py.png"


def test_its_size_and_its_theme_are_asked_of_prism(core, tmp_path):
    (tmp_path / "app.py").write_text("import os\nprint(os.environ.get('PRISM_SCREENSHOT_SIZE'), os.environ.get('PRISM_SCREENSHOT_THEME'))\n")
    said = [core.commands.run(COMMAND, program="app.py", **look)["said"].splitlines()[0] for look in ({}, {"width": 400, "height": 700, "theme": "light"})]
    assert said == ["None None", "400x700 light"]
    for wrong in ({"width": 400}, {"width": 5, "height": 5}, {"theme": "blue"}):
        with pytest.raises(ValueError):
            core.commands.run(COMMAND, program="app.py", **wrong)


LISTS = """\
import os, struct
with open(os.environ["PRISM_SCREENSHOT"], "wb") as file:
    file.write(bytes(16) + struct.pack(">II", 800, 600))
with open(os.environ["PRISM_SCREENSHOT_WIDGETS"], "w") as file:
    file.write(LIST)
"""


def _listing(tmp_path, text):
    (tmp_path / "app.py").write_text(f"LIST = {text!r}\n{LISTS}")


def test_where_each_widget_is_is_given_in_pixels(core, tmp_path):
    widget = {"code": "Lab.rate", "x": 10.2, "y": 20, "width": 100, "height": 30.0}
    _listing(tmp_path, json.dumps({"width": 400, "height": 300, "widgets": [widget]}))
    assert _drawn(core)["widgets"] == [{"code": "Lab.rate", "x": 20, "y": 40, "width": 200, "height": 60}]
    (tmp_path / "app.py").write_text(DRAWS)  # an older PRISM lists nothing
    assert _drawn(core)["widgets"] == []


@pytest.mark.parametrize(
    "text",
    ["", "[]", '{"width": 0, "widgets": []}', '{"width": 400, "widgets": [{"code": "a", "x": 1e300, "y": 0, "width": 1, "height": 1}]}',
     '{"width": 400, "widgets": [{"code": 3}]}', '{"width": 400, "widgets": [' + ", ".join(['{"code": "a", "x": 1, "y": 1, "width": 1, "height": 1}'] * 5001) + "]}"],
    ids=["nothing", "a list", "no width", "far away", "no name", "too many"],
)  # fmt: skip
def test_a_list_that_is_wrong_is_left_out(core, tmp_path, text):
    _listing(tmp_path, text)
    made = _drawn(core)
    assert made["picture"] and made["widgets"] == []


def test_what_went_wrong_is_said_and_no_old_picture_is_given(core, tmp_path):
    (tmp_path / "app.py").write_text(DRAWS)
    assert _drawn(core)["picture"]
    (tmp_path / "app.py").write_text("raise ValueError('no such field')\n")
    made = _drawn(core)
    assert made["picture"] == "" and "ValueError: no such field" in made["said"] and "code 1" in made["said"]


def test_a_program_that_is_not_of_prism_draws_nothing(core, tmp_path):
    (tmp_path / "app.py").write_text("")
    assert _drawn(core) == {"picture": "", "widgets": [], "said": NO_PICTURE}


def test_a_file_nothing_runs_says_so(core, tmp_path):
    (tmp_path / "notes.md").write_text("# Notes\n")
    made = _drawn(core, "notes.md")
    assert made["picture"] == "" and made["said"].startswith("No way to run")


def test_one_that_does_not_end_is_ended(core, tmp_path, monkeypatch):
    monkeypatch.setattr(window_pictures, "_MOST_SECONDS", 1.0)
    (tmp_path / "app.py").write_text("import time\ntime.sleep(60)\n")
    assert "after 1 seconds" in _drawn(core)["said"]


def test_stop_ends_it(core, tmp_path):
    (tmp_path / "app.py").write_text("import pathlib, time\npathlib.Path('began').touch()\ntime.sleep(60)\n")
    said = []
    drawing = threading.Thread(target=lambda: said.append(_drawn(core)["said"]))
    drawing.start()
    while not (tmp_path / "began").exists() and drawing.is_alive():
        drawing.join(0.02)
    core.commands.run("run.stop")
    drawing.join(20)
    assert said == ["stopped"]


def test_a_target_is_built_first(core, tmp_path):
    build, built = tmp_path / "builddir", []
    build.mkdir()
    program = write_program(build, "app", DRAWS)
    core.commands.command("meson.model")(lambda: BuildModel(build, targets=(Target("app", "executable", "id1", (program.name,)),)))
    core.commands.command("meson.build_target")(lambda target: built.append(target) or RunResult("meson compile", 0, False, 0.1))
    made = _drawn(core, "target:app")
    assert made["said"] == "drawing" and pathlib.Path(made["picture"]).name == "target_app.png" and built == ["app"]


def test_an_agent_must_ask(core):
    [info] = [info for info in core.commands.list() if info.name == COMMAND]
    assert info.mutating
