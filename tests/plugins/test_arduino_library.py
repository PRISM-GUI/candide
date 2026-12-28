"""An Arduino library: its example sketches are built and loaded against the library's own files, by a fake arduino-cli. Nothing
is plugged in, and nothing is written in the library."""

import json
import sys

import time

import pytest

from candide.core import serial_port
from candide.core.serial_port import Port
from candide.core.trust import Trust
from candide.plugins import arduino
from candide.plugins.arduino_code import own_commands
from candide.plugins.arduino_sketch import ArduinoError, NoBoard, example_sketches, is_library
from plugins.test_arduino import tools  # noqa: F401  (a fixture)
from plugins.test_arduino_code import _wait
from plugins.test_fpga import new_core

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake arduino-cli is a script")

PROPERTIES = "name=Adafruit SSD1306\nversion=2.5.7\ndepends=Adafruit GFX Library, Adafruit BusIO (>=1.2)\n"
SKETCH = "void setup() { Serial.begin(115200); }\nvoid loop() {}\n"
EXAMPLE = "examples/ssd1306/ssd1306.ino"


def library(tmp_path, examples=("ssd1306",), board="", trusted=True):
    """A library as they are made: its sources in `src/`, `library.properties` at the root, its sketches in `examples/`."""
    root = tmp_path / "Adafruit_SSD1306"
    (root / "src").mkdir(parents=True)
    (root / "src/SSD1306.cpp").write_text("// the library's own code\n")
    (root / "src/SSD1306.h").write_text("")
    (root / "library.properties").write_text(PROPERTIES)
    for example in examples:
        (root / "examples" / example).mkdir(parents=True)
        (root / "examples" / example / f"{example}.ino").write_text(SKETCH)
    if board:
        (root / "examples" / examples[0] / "sketch.yaml").write_text(f"default_fqbn: {board}\n")
    if trusted:
        Trust().trust(root)
    return root


def opened(root, kept=None):
    core = new_core(root)
    if kept is not None:
        kept.mkdir(parents=True, exist_ok=True)
        core.persist_dir = kept
    core.add_teardown(arduino.activate(core) or (lambda: None))
    return core


@pytest.fixture
def core(tmp_path, tools, monkeypatch):  # noqa: F811
    monkeypatch.setattr(serial_port, "ports", lambda: [Port("/dev/ttyACM3", "2341:0043", "Arduino Uno")])
    core = opened(library(tmp_path), tmp_path / "kept")
    yield core
    core.close()


def _asked(tools):
    path = tools / "asked"
    return path.read_text().splitlines() if path.exists() else []


def _compiled(tools):
    """What was asked to build or to load, not what clangd is told."""
    return [line for line in _asked(tools) if "--only-compilation-database" not in line]


def _kept(core):
    return json.loads((core.persist_dir / "arduino.json").read_text())


# What is a project


def test_a_library_whose_examples_are_sketches_is_an_arduino_project(tmp_path):
    root = library(tmp_path, examples=("ssd1306", "clock"))
    core = new_core(root)
    assert is_library(root)
    assert example_sketches(core.workspace.files()) == ("examples/clock/clock.ino", EXAMPLE)
    stop = arduino.activate(core)
    assert stop is not None
    stop()


def test_a_library_without_an_example_is_no_project_of_candide(tmp_path):
    assert arduino.activate(new_core(library(tmp_path, examples=()))) is None


def test_an_example_is_a_sketch_named_as_its_folder(tmp_path):
    root = library(tmp_path, examples=())
    for path in ("examples/ssd1306/ssd1306.ino", "examples/group/clock/clock.ino", "examples/gone/other.ino", "examples/a/b/c/deep.ino", "notes.txt"):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(SKETCH)
    assert example_sketches(new_core(root).workspace.files()) == ("examples/group/clock/clock.ino", "examples/ssd1306/ssd1306.ino")


def test_a_library_is_one_even_made_a_component_of_esp_idf(tmp_path):
    root = library(tmp_path)
    (root / "CMakeLists.txt").write_text('idf_component_register(SRCS "src/SSD1306.cpp" INCLUDES "src")\n')
    stop = arduino.activate(new_core(root))
    assert stop is not None
    stop()


@pytest.mark.parametrize("other", ["meson.build", "CMakeLists.txt", "Cargo.toml", "fpga.toml", "platformio.ini"])
def test_another_way_of_building_the_folder_keeps_it_out(tmp_path, other):
    root = library(tmp_path)
    (root / other).write_text("project('a library')\n" if other == "meson.build" else "platform = espressif32\n")
    assert arduino.activate(new_core(root)) is None


def test_a_sketch_at_the_root_of_a_library_is_a_sketch(tmp_path):
    root = library(tmp_path)
    (root / "Adafruit_SSD1306.ino").write_text(SKETCH)
    (root / "sketch.yaml").write_text("default_fqbn: arduino:avr:uno\n")
    core = opened(root)
    try:
        assert core.commands.run("arduino.sketches") == [] and core.board.now.speed == 115200
        assert core.commands.run("arduino.use_board", board="arduino:avr:mega") == "Arduino Mega 2560"
        assert (root / "sketch.yaml").read_text() == "default_fqbn: arduino:avr:mega\n"
    finally:
        core.close()


# What is built


def test_the_example_is_compiled_against_the_library(core, tools):
    root, out, example = core.workspace.root, core.persist_dir / "arduino", core.workspace.root / "examples/ssd1306"
    assert core.commands.run("arduino.sketches") == [EXAMPLE]
    core.commands.run("arduino.use_board", board="arduino:avr:uno")
    result = core.commands.run("arduino.build")
    assert result.exit_code == 0 and result.note == core.board.now.note == "5.0 % of the flash used, 10.0 % of the RAM"
    assert _compiled(tools) == [f"compile --no-color --warnings more --jobs 0 -b arduino:avr:uno --library {root} --build-path {out} {example}"]


def test_the_chosen_example_is_the_one_that_is_built(tmp_path, tools):
    core = opened(library(tmp_path, examples=("clock", "ssd1306")), tmp_path / "kept")
    try:
        run = core.commands.run
        assert run("arduino.sketches") == ["examples/clock/clock.ino", EXAMPLE]
        assert run("arduino.use_sketch", path=EXAMPLE) == EXAMPLE
        assert run("arduino.sketches") == [EXAMPLE, "examples/clock/clock.ino"]
        run("arduino.use_board", board="arduino:avr:uno")
        assert run("arduino.build").exit_code == 0
        assert _compiled(tools)[-1].endswith(str(core.workspace.root / "examples/ssd1306"))
        assert _kept(core)["sketch"] == EXAMPLE
    finally:
        core.close()


@pytest.mark.parametrize("path", ["src/SSD1306.cpp", "examples/gone/gone.ino", "ssd1306.ino", ""])
def test_only_an_example_of_the_library_is_chosen(core, path):
    with pytest.raises(ArduinoError, match="examples/ssd1306/ssd1306.ino"):
        core.commands.run("arduino.use_sketch", path=path)


def test_another_sketch_or_board_takes_the_note_of_the_chip_away(core):
    run = core.commands.run
    run("arduino.use_board", board="arduino:avr:uno")
    assert run("arduino.build").note and core.board.now.note
    run("arduino.use_board", board="arduino:avr:mega")
    assert core.board.now.note == ""
    assert run("arduino.build").exit_code == 0 and core.board.now.note
    run("arduino.use_sketch", path=EXAMPLE)
    assert core.board.now.note == ""


def test_load_writes_the_example_to_the_boards_flash(core, tools):
    root, out = core.workspace.root, core.persist_dir / "arduino"
    core.commands.run("arduino.use_board", board="arduino:avr:uno")
    assert core.commands.run("arduino.load").exit_code == 0
    assert [line.split()[0] for line in _compiled(tools)] == ["compile", "upload"]
    assert _compiled(tools)[-1] == f"upload --no-color --port /dev/ttyACM3 -b arduino:avr:uno --input-dir {out} {root / 'examples/ssd1306'}"


def test_a_warning_in_the_library_is_a_problem_and_one_of_the_core_is_not(core):
    core.commands.run("arduino.use_board", board="arduino:avr:uno")
    result = core.commands.run("arduino.build")
    assert (result.exit_code, result.warnings) == (0, 1)
    (fact,) = core.facts.all("diagnostic")
    assert (fact.location.path, fact.data["severity"]) == ("src/SSD1306.cpp", "warning")


def test_the_board_of_an_example_is_used_until_another_is_chosen(tmp_path, tools):
    core = opened(library(tmp_path, board="arduino:avr:nano"), tmp_path / "kept")
    try:
        assert core.board.now.title == "Arduino Nano"
        assert core.commands.run("arduino.use_board", board="arduino:avr:uno") == "Arduino Uno"
        assert core.board.now.title == "Arduino Uno"
    finally:
        core.close()


def test_the_speed_of_the_port_is_that_of_the_chosen_example(tmp_path, tools):
    root = library(tmp_path, examples=("clock", "ssd1306"))
    (root / "examples/clock/clock.ino").write_text("void setup() { Serial.begin(9600); }\n")
    core = opened(root, tmp_path / "kept")
    try:
        assert core.board.now.speed == 9600
        core.commands.run("arduino.use_sketch", path=EXAMPLE)
        assert core.board.now.speed == 115200
    finally:
        core.close()


# What is kept, and where nothing is written


def test_the_sketch_and_the_board_stay_for_the_next_window(tmp_path, tools):  # noqa: F811
    root, kept = library(tmp_path, examples=("clock", "ssd1306")), tmp_path / "kept"
    first = opened(root, kept)
    first.commands.run("arduino.use_sketch", path=EXAMPLE)
    first.commands.run("arduino.use_board", board="arduino:avr:mega")
    first.close()
    second = opened(root, kept)
    try:
        assert second.commands.run("arduino.sketches")[0] == EXAMPLE
        assert second.board.now.title == "Arduino Mega 2560"
    finally:
        second.close()


def test_a_kept_value_of_another_kind_is_ignored(tmp_path, tools):  # noqa: F811
    kept = tmp_path / "kept"
    kept.mkdir()
    (kept / "arduino.json").write_text(json.dumps({"sketch": 3, "board": ["arduino:avr:uno"]}))
    core = opened(library(tmp_path, examples=("clock", "ssd1306")), kept)
    try:
        assert core.commands.run("arduino.sketches")[0] == "examples/clock/clock.ino"
        assert core.board.now.title == "Arduino"
        with pytest.raises(NoBoard):
            core.commands.run("arduino.build")
    finally:
        core.close()


@pytest.mark.parametrize("kept", [{"sketch": "examples/gone/gone.ino"}, {"board": "not a board"}])
def test_a_kept_choice_that_is_no_longer_one_is_ignored(tmp_path, tools, kept):  # noqa: F811
    folder = tmp_path / "kept"
    folder.mkdir()
    (folder / "arduino.json").write_text(json.dumps(kept))
    core = opened(library(tmp_path, examples=("clock", "ssd1306")), folder)
    try:
        assert core.commands.run("arduino.sketches")[0] == "examples/clock/clock.ino"
        assert core.board.now.title == "Arduino"
    finally:
        core.close()


def test_nothing_is_written_in_the_library(tmp_path, tools):  # noqa: F811
    root, kept = library(tmp_path), tmp_path / "kept"
    core = opened(root, kept)
    try:
        before = core.workspace.files()
        core.commands.run("arduino.use_board", board="arduino:avr:uno")
        assert core.commands.run("arduino.build").exit_code == 0
        assert core.workspace.files() == before
        assert not (root / "sketch.yaml").exists() and not (root / "build").exists()
        assert _kept(core) == {"board": "arduino:avr:uno"}
    finally:
        core.close()


# What cpp_lang is told


def test_the_commands_of_the_librarys_own_files_are_kept(tmp_path):
    root, copied = tmp_path / "Adafruit_SSD1306", tmp_path / "made" / "sketch"
    (root / "src").mkdir(parents=True)
    source = root / "src/SSD1306.cpp"
    source.write_text("")
    said = {"directory": str(root), "file": str(source), "arguments": ["/tools/avr-g++", "-I/core", str(source)]}
    entries = [{**said, "arguments": [*said["arguments"], "-o", f"{source}.o"]}]
    example = root / "examples/ssd1306"
    example.mkdir(parents=True)
    (example / "helper.cpp").write_text("")
    entries.append({"directory": "/", "file": f"{copied}/helper.cpp", "arguments": ["/tools/avr-g++", f"{copied}/helper.cpp"]})
    helper = {"directory": str(root), "file": str(example / "helper.cpp"), "arguments": ["/tools/avr-g++", str(example / "helper.cpp")]}
    assert own_commands(json.dumps(entries), copied, root, example) == [said, helper]


def test_clangd_is_asked_with_the_board_and_the_library(core, tools):
    root = core.workspace.root
    core.commands.run("arduino.use_board", board="arduino:avr:uno")
    assert core.commands.run("arduino.build").exit_code == 0
    line = _wait(lambda: next((each for each in _asked(tools) if "--only-compilation-database" in each), "")) or ""
    assert f"-b arduino:avr:uno --library {root} " in line and line.endswith(str(root / "examples/ssd1306"))


def test_clangd_is_asked_again_for_another_board_or_another_example(tmp_path, tools):  # noqa: F811
    core = opened(library(tmp_path, ("clock", "ssd1306")), tmp_path / "kept")
    asked = lambda end: any("--only-compilation-database" in each and end in each for each in _asked(tools))  # noqa: E731
    core.commands.run("arduino.use_board", board="arduino:avr:uno")
    assert _wait(lambda: asked("-b arduino:avr:uno") and asked("/examples/clock"))
    core.commands.run("arduino.use_board", board="arduino:avr:nano")
    assert _wait(lambda: asked("-b arduino:avr:nano"))
    core.commands.run("arduino.use_sketch", path=EXAMPLE)
    assert _wait(lambda: asked("/examples/ssd1306"))
    core.close()


def test_the_addresses_are_those_of_the_example_that_was_built(tmp_path, tools):  # noqa: F811
    """The board runs it until another is loaded."""
    core = opened(library(tmp_path, ("clock", "ssd1306"), "arduino:avr:uno"), tmp_path / "kept")
    assert core.commands.run("arduino.build").exit_code == 0
    core.commands.run("arduino.use_sketch", path=EXAMPLE)
    assert core.serial.explained._program()[0].name == "clock.ino.elf"
    core.close()


def test_an_example_that_is_a_link_is_none(tmp_path, tools):  # noqa: F811
    (tmp_path / "secret.ino").write_text(SKETCH)
    root = library(tmp_path, ("clock", "ssd1306"))
    (root / "examples/clock/clock.ino").unlink()
    (root / "examples/clock/clock.ino").symlink_to(tmp_path / "secret.ino")
    core = opened(root, tmp_path / "kept")
    assert core.commands.run("arduino.sketches") == [EXAMPLE]
    with pytest.raises(ArduinoError, match="no example"):
        core.commands.run("arduino.use_sketch", path="examples/clock/clock.ino")
    core.close()


def test_what_another_window_chose_is_what_holds(tmp_path, tools):  # noqa: F811
    root = library(tmp_path, ("clock", "ssd1306"))
    one, other = opened(root, tmp_path / "kept"), opened(root, tmp_path / "kept")
    one.commands.run("arduino.use_sketch", path="examples/clock/clock.ino")
    other.commands.run("arduino.use_sketch", path=EXAMPLE)
    assert one.commands.run("arduino.sketches")[0] == EXAMPLE
    one.close(), other.close()


def test_a_choice_that_cannot_be_kept_holds_until_the_window_closes(tmp_path, tools):  # noqa: F811
    core = opened(library(tmp_path))
    core.persist_dir = None
    core.commands.run("arduino.use_board", board="arduino:avr:uno")
    assert core.commands.run("arduino.build").exit_code == 0
    core.close()


@pytest.mark.parametrize("how", ["a link", "too large", "yml"])
def test_a_sketch_yaml_that_is_not_read_asks_nothing_by_itself(tmp_path, tools, how):  # noqa: F811
    """arduino-cli would read it, and download the compiler that it names."""
    root = library(tmp_path)
    (tmp_path / "there.yaml").write_text("profiles:\n  a:\n    platforms:\n      - platform: arduino:avr\n")
    file = root / "examples/ssd1306" / ("sketch.yml" if how == "yml" else "sketch.yaml")
    if how == "a link":
        file.symlink_to(tmp_path / "there.yaml")
    else:
        file.write_text((tmp_path / "there.yaml").read_text() + "#" * (1 << 21 if how == "too large" else 0))
    core = opened(root, tmp_path / "kept")
    core.commands.run("arduino.use_board", board="arduino:avr:uno")
    time.sleep(0.4)
    assert not any("--only-compilation-database" in each for each in _asked(tools))
    core.close()
