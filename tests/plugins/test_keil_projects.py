"""A project of Keil µVision in Candide: found, and given the CMake files that build it, once."""

import pytest

from candide.core.core import open_workspace
from candide.plugins import cube_projects
from candide.plugins.keil import KeilError
from plugins.keil_help import file, group, uvprojx, write_project


@pytest.fixture
def opened():
    cores = []

    def open_it(root):
        cores.append(open_workspace(root))
        return cores[-1]

    yield open_it
    for core in cores:
        core.close()


def test_a_project_gets_its_cmake_files_once(tmp_path, opened):
    write_project(tmp_path)
    core = opened(tmp_path)
    assert core.commands.run("keil.projects") == ["MDK-ARM/blinky.uvprojx"]
    said = core.commands.run("keil.write_cmake", project="MDK-ARM/blinky.uvprojx")
    assert said.startswith("CMakeLists.txt, ")
    assert said.endswith("are written")
    assert (tmp_path / "CMakeLists.txt").is_file()
    assert (tmp_path / "cmake/startup.s").is_file() and (tmp_path / "cmake/STM32F103C8_FLASH.ld").is_file()
    lists = (tmp_path / "CMakeLists.txt").read_text()
    assert "\n    Core/main.c\n    cmake/startup.s)" in lists
    assert '    "-T${CMAKE_CURRENT_LIST_DIR}/cmake/STM32F103C8_FLASH.ld"' in lists
    assert "project(blinky C ASM)" in lists
    assert core.commands.run("keil.projects") == []
    with pytest.raises(KeilError, match="no project of Keil"):
        core.commands.run("keil.write_cmake", project="MDK-ARM/blinky.uvprojx")


def test_which_files_are_such_projects(tmp_path, opened):
    write_project(tmp_path / "firmware")
    write_project(tmp_path / "boards/disco")
    write_project(tmp_path / "a/b/c/too_deep")
    write_project(tmp_path / "built")
    (tmp_path / "built/CMakeLists.txt").write_text("project(built C)\n")
    write_project(tmp_path / "third_party/vendored")
    write_project(tmp_path / "top/under")
    (tmp_path / "top/CMakeLists.txt").write_text("project(top C)\n")
    core = opened(tmp_path)
    assert core.commands.run("keil.projects") == ["firmware/MDK-ARM/blinky.uvprojx", "boards/disco/MDK-ARM/blinky.uvprojx"]


def test_a_folder_that_has_both_kinds_of_project_file_names_the_uvprojx(tmp_path, opened):
    path = write_project(tmp_path)
    (tmp_path / "MDK-ARM/blinky.uvproj").write_text(path.read_text())
    assert opened(tmp_path).commands.run("keil.projects") == ["MDK-ARM/blinky.uvprojx"]


def test_the_case_of_the_names_on_the_disk_does_not_matter(tmp_path, opened):
    (tmp_path / "MDK-ARM").mkdir()
    (tmp_path / "USER").mkdir()
    (tmp_path / "USER/led.c").write_text("int led;\n")
    (tmp_path / "MDK-ARM/blinky.uvprojx").write_text(uvprojx(groups=[group("USER", [file("LED.C", "1", "..\\user\\LED.C")])]))
    core = opened(tmp_path)
    core.commands.run("keil.write_cmake", project="MDK-ARM/blinky.uvprojx")
    assert "\n    USER/led.c)" in (tmp_path / "CMakeLists.txt").read_text()


def test_a_path_that_leaves_the_project_is_not_found(tmp_path, opened):
    (tmp_path / "MDK-ARM").mkdir()
    (tmp_path / "MDK-ARM/blinky.uvprojx").write_text(uvprojx(groups=[group("USER", [file("led.c", "1", "..\\..\\..\\led.c")])]))
    core = opened(tmp_path)
    core.commands.run("keil.write_cmake", project="MDK-ARM/blinky.uvprojx")
    assert "#   The file ..\\..\\..\\led.c is not in the project" in (tmp_path / "MDK-ARM/CMakeLists.txt").read_text()


def test_a_link_that_leads_out_of_the_project_is_not_read(tmp_path, opened):
    elsewhere = tmp_path.parent / f"{tmp_path.name}-linked"
    elsewhere.mkdir()
    (elsewhere / "led.c").write_text("int led;\n")
    (tmp_path / "MDK-ARM").mkdir()
    (tmp_path / "USER").mkdir()
    (tmp_path / "USER/led.c").symlink_to(elsewhere / "led.c")
    (tmp_path / "MDK-ARM/blinky.uvprojx").write_text(uvprojx(groups=[group("USER", [file("led.c", "1", "..\\USER\\led.c")])]))
    core = opened(tmp_path)
    core.commands.run("keil.write_cmake", project="MDK-ARM/blinky.uvprojx")
    assert "#   The file ..\\USER\\led.c is not in the project" in (tmp_path / "MDK-ARM/CMakeLists.txt").read_text()


def test_the_files_go_to_the_folder_that_holds_the_project(tmp_path, opened):
    write_project(tmp_path / "firmware")
    core = opened(tmp_path)
    said = core.commands.run("keil.write_cmake", project="firmware/MDK-ARM/blinky.uvprojx")
    assert said.endswith("are written in firmware")
    lists = (tmp_path / "firmware/CMakeLists.txt").read_text()
    assert "\n    Core/main.c" in lists


def test_nothing_is_written_over_a_file_or_through_a_link(tmp_path, opened):
    root = tmp_path
    write_project(root)
    elsewhere = tmp_path.parent / f"{tmp_path.name}-written"
    elsewhere.mkdir()
    (root / "cmake").symlink_to(elsewhere)
    core = opened(root)
    with pytest.raises(KeilError, match="nothing is written"):
        core.commands.run("keil.write_cmake", project="MDK-ARM/blinky.uvprojx")
    (root / "cmake").unlink()
    (root / "cmake").mkdir()
    (root / "cmake/keil.h").write_text("# of the project\n")
    with pytest.raises(KeilError, match="is there already"):
        core.commands.run("keil.write_cmake", project="MDK-ARM/blinky.uvprojx")
    assert not (root / "CMakeLists.txt").exists() and not list(elsewhere.iterdir())


def test_when_one_file_cannot_be_written_none_is(tmp_path, opened, monkeypatch):
    write_project(tmp_path)
    core, real, full = opened(tmp_path), cube_projects.write_atomic, [True]

    def write(path, text):
        if path.name.endswith(".ld") and full[0]:
            raise OSError(28, "No space left on device")
        real(path, text)

    monkeypatch.setattr(cube_projects, "write_atomic", write)
    with pytest.raises(KeilError, match="No space left"):
        core.commands.run("keil.write_cmake", project="MDK-ARM/blinky.uvprojx")
    assert not (tmp_path / "CMakeLists.txt").exists()
    full.clear(), full.append(False)
    assert "are written" in core.commands.run("keil.write_cmake", project="MDK-ARM/blinky.uvprojx")
