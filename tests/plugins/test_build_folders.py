"""What one does with a build folder beside building in it, with the real Meson and CMake."""

import contextlib
import pathlib
import shutil
import subprocess
import threading

import pytest

from candide.core.core import open_workspace
from candide.core.trust import Trust

pytestmark = pytest.mark.timeout(180)

HELLO = "int main(void) { return 0; }\n"
MESON = """project('demo', 'c', version: '1.2', default_options: ['warning_level=3'])
executable('hello', 'hello.c', install: true)
install_data('notes.txt', install_tag: 'docs')
"""
OPTIONS = "option('board', type: 'combo', choices: ['f7', 'h7'], value: 'h7', description: 'Which board')\noption('fast', type: 'boolean', value: false)\n"
CMAKE = """cmake_minimum_required(VERSION 3.20)
project(demo C)
set(CPACK_GENERATOR TGZ)
set(CPACK_PACKAGE_FILE_NAME demo-1.2)
include(CPack)
option(FAST "Go fast" OFF)
set(BOARD h7 CACHE STRING "Which board")
add_executable(hello hello.c)
install(TARGETS hello)
install(FILES notes.txt DESTINATION share COMPONENT docs)
"""


def _git(root, *words):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *words], cwd=root, check=True, capture_output=True)


@pytest.fixture(params=["meson", "cmake"])
def built(request, tmp_path):
    """The build system's commands, on a project whose folder "b" is built."""
    system = request.param
    if shutil.which(system) is None:
        pytest.skip(f"needs {system}")
    root = tmp_path / "demo"
    root.mkdir()
    texts = {"hello.c": HELLO, "notes.txt": "n\n"} | ({"meson.build": MESON, "meson_options.txt": OPTIONS} if system == "meson" else {"CMakeLists.txt": CMAKE})
    for name, text in texts.items():
        (root / name).write_text(text)
    _git(root, "init", "-q")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "all")
    Trust().trust(root)
    core = open_workspace(root)

    def run(command, /, **arguments):
        return core.commands.run(f"{system}.{command}", **arguments)

    run.system, run.root, run.core = system, root, core
    assert run("setup", name="b").exit_code == 0 and run("build").exit_code == 0
    yield run
    core.close()


def _program(run) -> pathlib.Path:
    return next((path for path in run.root.glob("b/hello*") if path.is_file()), run.root / "b/hello")


def test_what_was_built_is_deleted_and_the_folder_stays_set_up(built):
    assert _program(built).is_file()
    assert built("clean").exit_code == 0
    assert not _program(built).is_file() and built("model").targets


def test_it_is_installed_below_a_folder(built):
    result = built("install", into="b/installed")
    assert result.exit_code == 0, result
    assert [path.parent.name for path in (built.root / "b/installed").rglob("hello*")] == ["bin"]
    with pytest.raises(ValueError, match="not a folder of the project"):
        built("install", into="../elsewhere")


def test_one_part_is_installed_without_the_rest(built):
    assert built("installed_parts") == (["docs", "runtime"] if built.system == "meson" else ["Unspecified", "docs"])
    result = built("install", into="b/part", part="docs")
    assert result.exit_code == 0, result
    assert [path.name for path in (built.root / "b/part").rglob("*") if path.is_file()] == ["notes.txt"]
    with pytest.raises(ValueError, match="installs no 'nope'"):
        built("install", into="b/part", part="nope")


def test_an_archive_is_made(built):
    result = built("package")
    assert result.exit_code == 0 and result.note == ("demo-1.2.tar.xz" if built.system == "meson" else "demo-1.2.tar.gz"), result


def test_several_options_change_at_once(built):
    values = {"board": "f7", "fast": "true"} if built.system == "meson" else {"BOARD": "f7", "FAST": "true"}
    assert built("configure_all", values=values).exit_code == 0
    said = {option.name.lower(): option.value for option in built("model").options}
    assert said["board"] == "f7" and said["fast"] is True


def test_what_the_project_offers_before_it_is_set_up(built):
    choices = built("setup_choices")
    said = {option.name.lower(): (option.value, option.description) for option in choices.options if option.section == "user"}
    assert said["board"] == ("h7", "Which board") and said["fast"][0] is False
    if built.system == "meson":
        assert next(option.value for option in choices.options if option.name == "warning_level") == "3"


def test_meson_is_not_run_to_read_the_options_of_a_folder_nobody_trusts(tmp_path, monkeypatch):
    (tmp_path / "meson.build").write_text(MESON)
    (tmp_path / "gcc.ini").write_text("[binaries]\nc = 'gcc'\n")
    core = open_workspace(tmp_path)
    monkeypatch.setattr(core.runner, "run", lambda *_args, **_more: pytest.fail("a program was started"))
    try:
        choices = core.commands.run("meson.setup_choices")
        assert choices.options == () and choices.native_files == ("gcc.ini",)
    finally:
        core.close()


def test_a_folder_is_deleted_and_the_next_one_is_used(built):
    assert built("setup", name="c").exit_code == 0 and built.core.workspace.active_build.name == "c"
    built("delete_folder", name="c")
    assert not (built.root / "c").exists() and built.core.workspace.active_build.name == "b"
    with pytest.raises(ValueError, match="no .* build folder"):
        built("delete_folder", name="../demo")
    built("delete_folder", name="b")
    assert built("folders") == [] and built.core.workspace.active_build is None and (built.root / "hello.c").is_file()


def test_a_folder_that_something_still_writes_in_is_deleted(built):
    folder, stopped = built.root / "b", threading.Event()

    def write() -> None:
        while not stopped.is_set():
            for number in range(50):
                with contextlib.suppress(OSError):
                    (folder / f"late{number}").write_text("x")

    writer = threading.Thread(target=write)
    writer.start()
    try:
        for _ in range(3):
            built("delete_folder", name="b")
            assert not folder.exists() and list(built.root.glob("*deleted*")) == []
            assert built("setup", name="b").exit_code == 0
    finally:
        stopped.set()
        writer.join()


def test_a_link_to_a_build_folder_elsewhere_is_not_deleted(built, tmp_path):
    shutil.move(built.root / "b", tmp_path / "elsewhere")
    try:
        (built.root / "b").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    except OSError:
        pytest.skip("no links here")
    if "b" in built("folders"):
        with pytest.raises(ValueError, match="not a folder of the project"):
            built("delete_folder", name="b")
    assert any((tmp_path / "elsewhere").iterdir())
