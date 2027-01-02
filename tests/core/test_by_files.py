"""The plugins a project has by its files come and go while it is open: nobody opens it again."""

import subprocess
import time

import pytest

from conftest import remove

from candide.core.build_system import build_system, build_systems
from candide.core.core import open_workspace
from candide.core.trust import Trust

MESON = "project('a', 'c')\n"
MODULE = "module counter(input clk);\nendmodule\n"


def wait(true, seconds=20.0):
    until = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < until, "it did not come"
        time.sleep(0.02)


@pytest.fixture
def core(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    Trust().trust(root)
    core = open_workspace(root)
    yield core
    core.close()


def has(core, name):
    return name in {info.name for info in core.commands.list()}


def write(core, name, text):
    file = core.workspace.root / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("system, files", {
    "meson": {"meson.build": MESON},
    "cmake": {"CMakeLists.txt": "project(a)\n"},
    "cargo": {"Cargo.toml": '[package]\nname = "a"\nversion = "0.1.0"\n', "src/main.rs": "fn main() {}\n"},
    "go": {"go.mod": "module a\n"},
    "node": {"package.json": '{"scripts": {"build": "true"}}'},
    "make": {"Makefile": "a: a.c\n\tcc a.c\n", "a.c": "int main(void) { return 0; }\n"},
    "arduino": {"project.ino": "void setup() {}\nvoid loop() {}\n"},
    "platformio": {"platformio.ini": "[env:uno]\nboard = uno\n"},
    "just": {"justfile": "a:\n  true\n"},
    "fpga": {"fpga.toml": 'top = "counter"\n'},
}.items(), ids=lambda each: each if isinstance(each, str) else "")
def test_a_build_system_comes_and_goes_with_its_files(core, system, files):
    assert build_system(core) is None

    for name, text in files.items():
        write(core, name, text)
    wait(lambda: build_system(core) == system)

    remove(core.workspace.root / next(iter(files)))
    wait(lambda: build_system(core) is None)
    assert not core.workspace.build_systems and not core.build_environments and core.board.now is None


@pytest.mark.parametrize("name, text", [
    ("counter.v", MODULE), ("fpga.toml", 'board = "tangnano20k"\n'), ("pyproject.toml", '[project]\nname = "a"\nversion = "1"\ndependencies = ["litex"]\n'),
])
def test_an_empty_folder_becomes_an_fpga_project(core, name, text):
    assert has(core, "fpga.waves") and not has(core, "fpga.simulate")

    write(core, name, text)

    wait(lambda: has(core, "fpga.simulate") and core.hdl_design is not None)
    assert has(core, "fpga.waves") and has(core, "fpga.soc") and has(core, "fpga.chip")


def test_a_file_that_describes_hardware_only_once_it_is_written_is_seen(core):
    write(core, "counter.v", "")
    time.sleep(1.0)
    assert not has(core, "fpga.simulate")

    write(core, "counter.v", MODULE)

    wait(lambda: has(core, "fpga.simulate"))


def test_who_asks_is_told_once_the_new_commands_are_there(core):
    told = []
    core.plugins_by_files.observe(lambda: told.append(build_system(core)))

    write(core, "meson.build", MESON)

    wait(lambda: told)
    assert told == ["meson"]


def test_another_build_system_takes_over(core):
    write(core, "Makefile", "a: a.c\n\tcc a.c\n")
    write(core, "a.c", "int main(void) { return 0; }\n")
    wait(lambda: build_system(core) == "make")

    write(core, "CMakeLists.txt", "project(a)\n")

    wait(lambda: build_systems(core) == ["cmake"])
    assert not has(core, "make.build")


@pytest.mark.parametrize("file", ["meson.build", "CMakeLists.txt"])
def test_gateware_and_firmware_live_together(core, file):
    system = "meson" if file == "meson.build" else "cmake"
    write(core, "fpga.toml", 'board = "tangnano20k"\n')
    write(core, file, MESON)
    wait(lambda: set(build_systems(core)) == {"fpga", system})
    wait(lambda: core.board.now is not None)
    assert build_system(core) == system and has(core, "fpga.simulate") and core.board.now.load == "fpga.load"


def test_a_firmware_in_a_folder_below_is_built_beside_the_design(core):
    write(core, "pyproject.toml", '[project]\nname = "a"\nversion = "1"\ndependencies = ["litex"]\n')
    write(core, "fpga.toml", 'board = "tangnano20k"\n')
    write(core, "firmware/linker.ld", "")
    write(core, "firmware/meson.build", MESON)

    wait(lambda: build_systems(core) == ["fpga", "meson"])
    assert core.commands.run("meson.setup_choices") is not None
    wait(lambda: core.board.now is not None)
    assert core.board.now.load == "fpga.load"


def test_a_plugin_that_cannot_start_leaves_the_others(core, monkeypatch):
    from candide.plugins import meson

    monkeypatch.setattr(meson, "MesonPlugin", lambda _core: 1 / 0)
    write(core, "meson.build", MESON)
    write(core, "fpga.toml", 'top = "counter"\n')

    wait(lambda: has(core, "fpga.simulate") and ("meson", "division by zero") in core.plugin_failures)


def _git(core, *what):
    subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b", *what], cwd=core.workspace.root, check=True, capture_output=True)


def test_git_init_brings_the_commands_of_git(core):
    """An agent in a new folder runs it, and commits next."""
    write(core, ".gitignore", "build/\n")
    write(core, "build/a.c", "int a;\n")
    wait(lambda: "build/a.c" in core.own_files())
    assert not has(core, "git.commit")

    _git(core, "init")

    wait(lambda: has(core, "git.commit") and has(core, "git.status"))
    wait(lambda: "build/a.c" not in core.own_files())
    assert core.change_review is not None
    assert [change.path for change in core.commands.run("git.status").files] == [".gitignore"]


def test_git_goes_with_its_folder_and_comes_back(core):
    for _again in range(2):
        _git(core, "init")
        wait(lambda: has(core, "git.commit"))
        (core.workspace.root / ".git").rename(core.workspace.root.parent / f"gone{_again}")
        wait(lambda: not has(core, "git.commit"))
    assert not core.plugin_failures


def test_a_plugin_that_could_not_start_starts_once_it_can(core, monkeypatch):
    from candide.plugins import meson

    class Broken:
        def __init__(self, core):
            core.commands.command("meson.half")(lambda: None)
            raise OSError("it cannot be read")

    with monkeypatch.context() as broken:
        broken.setattr(meson, "MesonPlugin", Broken)
        write(core, "meson.build", MESON)
        wait(lambda: ("meson", "it cannot be read") in core.plugin_failures)
        assert not has(core, "meson.half")
        assert build_system(core) is None

    write(core, "meson.build", MESON + "# mended\n")
    wait(lambda: build_system(core) == "meson")
