"""The plain templates Candide ships: what they make builds, and its tests pass."""

import ast
import json
import shutil
import subprocess
import sys
import tomllib

import pytest

from candide.core.copier_form import default_of, error_of, load_questions
from candide.core.new_project import generate
from candide.core.templates import own_templates
from tests_helpers_cargo import needs_cargo

MESON, PYTHON, RUST, FORTRAN, NODE, FPGA, FPGA_BOARD, MCU_BOARD = own_templates()
HOSTILE = 'a "quoted" \\ {{ 7 * 7 }} """ line'


def made(tmp_path, template, **answers):
    folder = tmp_path / "made"
    generate(template, folder, {"project_name": "My tool", **answers})
    return folder


def files(folder):
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file() and ".git/" not in p.as_posix() + "/"}


@pytest.mark.skipif(not shutil.which("c++") or not shutil.which("cc") or sys.platform == "win32", reason="no compiler")
@pytest.mark.parametrize("language", ["cpp", "c"])
@pytest.mark.parametrize("kind", ["program", "library"])
def test_a_meson_project_builds_and_its_test_passes(tmp_path, language, kind):
    folder = made(tmp_path, MESON, language=language, kind=kind)
    meson = [sys.executable, "-P", "-m", "mesonbuild.mesonmain"]
    done = subprocess.run([*meson, "setup", "build", "--fatal-meson-warnings", "-Dwerror=true"], cwd=folder, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout
    for step in ("compile", "test"):
        done = subprocess.run([*meson, step, "-C", "build"], cwd=folder, capture_output=True, text=True)
        assert done.returncode == 0, done.stdout
    if kind == "program":
        assert subprocess.run([folder / "build" / "my_tool"], capture_output=True, text=True).stdout == "2 + 3 = 5\n"
    assert (folder / "src" / f"main.{language}").exists() == (kind == "program")


def _runs(folder, *argv):
    done = subprocess.run(argv, cwd=folder, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


@needs_cargo
@pytest.mark.parametrize("kind", ["program", "library"])
def test_a_rust_crate_builds_without_a_warning_and_its_tests_pass(tmp_path, kind):
    folder = made(tmp_path, RUST, kind=kind, description=HOSTILE, author=HOSTILE)
    package = tomllib.loads((folder / "Cargo.toml").read_text(encoding="utf-8"))["package"]
    assert (package["name"], package["description"], package["authors"]) == ("my-tool", HOSTILE, [HOSTILE])
    said = _runs(folder, "cargo", "test", "--offline")
    assert said.count("1 passed") == 3 and (folder / "src/main.rs").exists() == (kind == "program")
    if kind == "program":
        assert _runs(folder, "cargo", "run", "--offline", "-q") == "2 + 3 = 5\n"


@pytest.mark.skipif(not shutil.which("gfortran"), reason="needs gfortran")
@pytest.mark.parametrize("kind", ["program", "library"])
def test_a_fortran_project_builds_and_its_test_passes(tmp_path, kind):
    folder, meson = made(tmp_path, FORTRAN, kind=kind), [sys.executable, "-P", "-m", "mesonbuild.mesonmain"]
    _runs(folder, *meson, "setup", "build", "--fatal-meson-warnings", "-Dwerror=true")
    _runs(folder, *meson, "compile", "-C", "build")
    _runs(folder, *meson, "test", "-C", "build")
    if kind == "program":
        assert _runs(folder, folder / "build/my_tool") == "2 + 3 = 5\n"


def test_a_node_project_runs_its_tests_without_its_packages(tmp_path):
    from candide.core import npm

    folder = made(tmp_path, NODE, description=HOSTILE, author=HOSTILE)
    package = json.loads((folder / "package.json").read_text(encoding="utf-8"))
    assert (package["name"], package["description"], package["author"]) == ("my-tool", HOSTILE, HOSTILE)
    if int(_runs(folder, npm.node(), "-p", "process.versions.node.split('.')[0]")) < 24:
        pytest.skip("this node does not run TypeScript")
    assert _runs(folder, npm.node(), "src/main.ts") == "2 + 3 = 5\n"
    assert "pass 2" in _runs(folder, npm.node(), "--test")


@pytest.mark.parametrize("command", [True, False])
def test_a_python_package_runs_its_test(tmp_path, command):
    folder = made(tmp_path, PYTHON, command=command, description=HOSTILE, author=HOSTILE)
    project = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["description"] == HOSTILE and project["project"]["name"] == "my-tool"
    assert project["project"].get("scripts") == ({"my-tool": "my_tool.__main__:main"} if command else None)
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "pythonpath=src"], cwd=folder, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stdout
    if command:
        run = [sys.executable, "-m", "my_tool", "2", "3"]
        assert subprocess.run(run, cwd=folder / "src", capture_output=True, text=True).stdout == "5\n"
    for file in folder.rglob("*.py"):
        ast.parse(file.read_text(encoding="utf-8"))


@pytest.mark.parametrize("template", [MESON, PYTHON, RUST, FORTRAN, NODE])
def test_what_is_not_wanted_is_left_out_and_nothing_is_left_of_the_template(tmp_path, template):
    folder = made(tmp_path, template, license="none", github_ci=False)
    there = files(folder)
    assert "LICENSE" not in there and not any(name.startswith(".github") for name in there)
    assert "README.md" in there and ".gitignore" in there and not any("{" in name or name.endswith(".jinja") for name in there)
    log = subprocess.run(["git", "-C", str(folder), "status", "--porcelain"], capture_output=True, text=True)
    assert log.stdout == ""


def test_the_ci_of_a_package_tests_each_python_from_the_oldest(tmp_path):
    text = (made(tmp_path, PYTHON, python="3.13") / ".github" / "workflows" / "ci.yml").read_text()
    assert 'python: ["3.13", "3.14"]' in text and "python-version: ${{ matrix.python }}" in text


@pytest.mark.parametrize("template", [MESON, PYTHON, RUST, FORTRAN, NODE])
def test_the_form_can_ask_everything(template):
    import pathlib

    questions = {q.name: q for q in load_questions(pathlib.Path(template.source) / "copier.yml", {})}
    assert {"project_name", "project_slug", "license", "github_ci"} <= questions.keys()
    slug = questions["project_slug"]
    assert default_of(slug, {"project_name": "3D Things"}) == "p_3d_things"
    assert error_of(slug, {"project_slug": "tests"}) and error_of(slug, {"project_slug": "a-b"}) and not error_of(slug, {"project_slug": "a_b"})
    json.dumps([q.default for q in questions.values()])


@pytest.mark.parametrize(("language", "suffix"), [("vhdl", "vhd"), ("verilog", "v")])
def test_an_fpga_module_has_a_test_bench_candide_finds(tmp_path, language, suffix):
    from candide.plugins.hdl_project import benches, files_of, read_project

    folder = made(tmp_path, FPGA, language=language)
    assert files(folder) >= {"README.md", ".gitignore", "fpga.toml", f"src/my_tool.{suffix}", f"test/my_tool_tb.{suffix}"}
    assert not any("{" in name or name.endswith(".jinja") for name in files(folder))
    project = read_project(folder)
    assert (project.top, files_of(folder, project.sources)) == ("my_tool", [f"src/my_tool.{suffix}"])
    assert [bench.name for bench in benches(folder, project, lambda path: path.read_text())] == ["my_tool_tb"]
    assert "{{" not in "".join(path.read_text() for path in folder.rglob("*") if path.is_file() and ".git/" not in path.as_posix())


def test_a_module_is_not_named_as_the_language_forbids():
    import pathlib

    slug = {q.name: q for q in load_questions(pathlib.Path(FPGA.source) / "copier.yml", {})}["project_slug"]
    assert default_of(slug, {"project_name": "7 segments"}) == "m_7_segments"
    assert all(error_of(slug, {"project_slug": wrong}) for wrong in ("Entity", "a__b", "a_", "_a", "3a", "a-b", ""))
    assert not error_of(slug, {"project_slug": "uart_tx2"})


@pytest.mark.parametrize(("language", "suffix"), [("vhdl", "vhd"), ("verilog", "v")])
@pytest.mark.parametrize(("board", "ending"), [("tangnano20k", "cst"), ("ulx3s", "lpf"), ("gatemate_evb", "ccf"), ("icebreaker", "pcf"), ("icestick", "pcf"), ("ice40_hx8k", "pcf")])
def test_a_blinking_led_is_ready_for_its_board(tmp_path, board, ending, language, suffix):
    from candide.plugins.fpga_boards import read_board
    from candide.plugins.hdl_project import benches, files_of, read_project

    folder = made(tmp_path, FPGA_BOARD, board=board, chip="12F", language=language)
    project = read_project(folder)
    assert (project.board, project.chip, project.pins) == (board, "12F" if board == "ulx3s" else "", f"pins/{board}.{ending}")
    assert [path.name for path in (folder / "pins").iterdir()] == [f"{board}.{ending}"]
    assert read_board(project.board).chip(project.chip)
    assert files_of(folder, project.sources) == [f"src/my_tool.{suffix}"]
    assert [bench.name for bench in benches(folder, project, lambda path: path.read_text())] == ["my_tool_tb"]
    text = (folder / f"src/my_tool.{suffix}").read_text()
    assert str(read_board(board).clock * 500_000) in text and ("wifi_gpio0" in text) == (board == "ulx3s")
    assert not any("{%" in path.read_text() for path in folder.rglob("*") if path.is_file() and ".git/" not in path.as_posix())


def test_the_form_offers_every_board_and_chip():
    import pathlib

    from candide.plugins.fpga_boards import _files, read_board

    questions = {q.name: q for q in load_questions(pathlib.Path(FPGA_BOARD.source) / "copier.yml", {})}
    assert {value for _, value in questions["board"].choices} == set(_files()) - {"upduino"}  # its clock needs a jumper to be soldered first
    assert [value for _, value in questions["chip"].choices] == list(read_board("ulx3s").chips)


@pytest.mark.parametrize(
    ("template", "answers", "library"),
    [
        (FPGA, {"language": "amaranth"}, "amaranth"),
        (FPGA, {"language": "migen"}, "migen"),
        *((FPGA_BOARD, {"language": "amaranth", "board": board, "chip": "25F"}, "amaranth") for board in ("tangnano20k", "ulx3s", "gatemate_evb", "icebreaker", "icestick", "ice40_hx8k")),
        (FPGA_BOARD, {"language": "litex", "board": "icebreaker"}, "litex"),
        *(
            (FPGA_BOARD, {"language": "litex", "board": board, "chip": "25F", "design": design}, "litex")
            for board in ("tangnano20k", "ulx3s", "gatemate_evb") for design in ("led", "soc")
        ),
    ],
)
def test_a_design_in_python_is_one_candide_simulates_and_builds(tmp_path, template, answers, library):
    from candide.core.python_env import read_project as read_python_project
    from candide.plugins.fpga_boards import read_board
    from candide.plugins.hdl_project import benches, file_of_top, files_of, read_project
    from candide.plugins.hdl_python import library_of

    folder = made(tmp_path, template, **answers)
    project, read = read_project(folder), lambda path: path.read_text()
    assert library_of(folder, read_python_project(folder)) == library
    assert file_of_top(folder, project, files_of(folder, project.sources), read) == "src/my_tool.py"
    assert [bench.path for bench in benches(folder, project, read)] == ["test/my_tool_sim.py"]
    if template is FPGA_BOARD:
        assert read_board(project.board).chip(project.chip)
        assert (folder / (project.pins or "src/board.py")).is_file() and bool(project.pins) != bool(project.platform)
    there = [path for path in folder.rglob("*") if path.is_file() and ".git/" not in path.as_posix()]
    assert not any("{" in path.name or path.suffix == ".jinja" or path.name.startswith(".jinja") for path in there)
    assert not any("{%" in path.read_text() or "\n\n\n\n" in path.read_text() for path in there)
    for file in folder.rglob("*.py"):
        ast.parse(file.read_text(encoding="utf-8"))


def _numbers(text, name):
    import re

    return int(re.search(rf"^#define {name}\b.*?(0x[0-9A-F]+|\d+)", text, re.MULTILINE).group(1), 0)


@pytest.mark.parametrize("language", ["cpp", "c"])
@pytest.mark.parametrize("board", ["stm32f746g_disco", "stm32h7b3i_dk", "nucleo_f446re", "nucleo_f411re", "nucleo_g474re", "nucleo_h743zi", "blackpill_f411"])
def test_a_blinking_led_is_ready_for_its_stm32(tmp_path, board, language):
    from candide.plugins.mcu_boards import read_board, read_project

    folder = made(tmp_path, MCU_BOARD, board=board, language=language)
    assert files(folder) - {".copier-answers.yml"} == {
        "README.md", ".gitignore", "board.toml", "cross.ini", "meson.build", "memory.ld", "src/board.h", "src/startup.c", f"src/main.{language}",
    }
    project, known = read_project((folder / "board.toml").read_text()), read_board(board)
    assert (project.board, project.cross) == (board, "cross.ini")
    layout = (folder / "memory.ld").read_text()
    assert f"LENGTH = {known.flash.size // 1024}K" in layout and f"ORIGIN = {known.ram.start:#010x}, LENGTH = {known.ram.size // 1024}K" in layout
    registers = (folder / "src/board.h").read_text()
    assert _numbers(registers, "LED_BSRR") == _numbers(registers, "LED_MODER") + 0x18
    assert ("SUPPLY" in (folder / "src/startup.c").read_text()) == ("h7" in board)
    assert not any("{%" in path.read_text() or "{{" in path.read_text() for path in folder.rglob("*") if path.is_file() and ".git/" not in path.as_posix())


@pytest.mark.parametrize("language", ["cpp", "c"])
@pytest.mark.parametrize(
    ("board", "pin"), [("esp32_devkitc", 5), ("esp32s3_devkitc", 48), ("esp32c3_devkitm", 8), ("esp32c6_devkitc", 8), ("esp32s31_korvo", 37)]
)
def test_a_blinking_led_is_ready_for_its_esp32(tmp_path, board, pin, language):
    from candide.plugins.mcu_boards import idf_target, is_idf, read_board, read_project

    folder = made(tmp_path, MCU_BOARD, board=board, language=language, led_pin="48")
    assert files(folder) - {".copier-answers.yml"} == {
        "README.md", ".gitignore", ".clangd", "board.toml", "CMakeLists.txt", "sdkconfig.defaults", "main/CMakeLists.txt", "main/led.c", "main/led.h", f"main/main.{language}",
    }
    assert read_project((folder / "board.toml").read_text()).board == board and is_idf((folder / "CMakeLists.txt").read_text())
    assert idf_target((folder / "sdkconfig.defaults").read_text()) == read_board(board).chip
    assert f"GPIO_NUM_{pin}" in (folder / "main/led.c").read_text()


@pytest.mark.parametrize("language", ["cpp", "c"])
@pytest.mark.parametrize("board", ["pico", "pico2"])
def test_a_blinking_led_is_ready_for_its_pico(tmp_path, board, language):
    from candide.plugins.mcu_boards import read_board, read_project
    from candide.plugins.pico_sdk import board_name, is_pico

    folder = made(tmp_path, MCU_BOARD, board=board, language=language)
    assert files(folder) - {".copier-answers.yml"} == {
        "README.md", ".gitignore", "board.toml", "CMakeLists.txt", "pico_sdk_import.cmake", f"src/main.{language}",
    }
    cmake = (folder / "CMakeLists.txt").read_text()
    assert is_pico(cmake) and board_name("", cmake) == board == read_project((folder / "board.toml").read_text()).board
    assert read_board(board).title in (folder / "README.md").read_text() and f"src/main.{language})" in cmake


@pytest.mark.parametrize(
    ("board", "name"),
    [
        ("arduino_uno", "Arduino Uno"), ("arduino_nano", "Arduino Nano"), ("arduino_mega", "Arduino Mega 2560"),
        ("arduino_uno_r4_minima", "Arduino Uno R4 Minima"), ("arduino_uno_r4_wifi", "Arduino Uno R4 WiFi"),
    ],
)
def test_a_blinking_led_is_ready_for_its_arduino(tmp_path, board, name):
    from candide.plugins.arduino_sketch import said_board

    folder = made(tmp_path, MCU_BOARD, board=board, project_slug="made")
    assert files(folder) - {".copier-answers.yml"} == {"README.md", ".gitignore", "sketch.yaml", "made.ino"}
    assert said_board((folder / "sketch.yaml").read_text()).title == name and name in (folder / "README.md").read_text()


def test_the_form_offers_every_microcontroller_board():
    import pathlib

    from candide.plugins.mcu_boards import names

    questions = {q.name: q for q in load_questions(pathlib.Path(MCU_BOARD.source) / "copier.yml", {})}
    assert sorted(value for _, value in questions["board"].choices if not value.startswith("arduino")) == names()
    slug = questions["project_slug"]
    assert default_of(slug, {"project_name": "3D Things"}) == "p_3d_things"
    assert all(error_of(slug, {"project_slug": wrong}) for wrong in ("a-b", "3a", "", "flash", "test", "picotool", "\u00e9t\u00e9")) and not error_of(slug, {"project_slug": "blink_2"})
