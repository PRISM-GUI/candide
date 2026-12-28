"""A project of STM32CubeIDE in Candide: found, and given the CMake files that build it, once."""

import pytest

from candide.core.core import open_workspace
from candide.plugins import cube_projects
from candide.plugins.cube_ide import CubeError
from plugins.test_cube_ide import configuration, cproject, option, project_file, tool


@pytest.fixture
def opened():
    cores = []

    def open_it(root):
        cores.append(open_workspace(root))
        return cores[-1]

    yield open_it
    for core in cores:
        core.close()


def cube_files(folder, includes=("../Core/Inc",)):
    folder.mkdir(parents=True, exist_ok=True)
    compiler = tool("tool.c.compiler", option("tool.c.compiler.option.includepaths", "", includes))
    (folder / ".cproject").write_text(cproject(configuration("Debug", compiler)))
    (folder / ".project").write_text(project_file("blinky"))
    return folder


def test_a_project_gets_its_cmake_files_once(tmp_path, opened):
    cube_files(tmp_path, includes=("../Core/Inc", "C:/Users/me/blinky/Drivers/DSP/Inc", "D:/other/Inc"))
    (tmp_path / "Drivers/DSP/Inc").mkdir(parents=True)
    core = opened(tmp_path)
    assert core.commands.run("cube.projects") == ["."]
    said = core.commands.run("cube.write_cmake")
    assert said == "CMakeLists.txt and cmake/gcc-arm-none-eabi.cmake are written. Its first lines name what to check: 2"
    lists = (tmp_path / "CMakeLists.txt").read_text()
    assert (
        "project(blinky C ASM)" in lists
        and "    Drivers/DSP/Inc)" in lists
        and "#   The include folder D:/other/Inc is on another computer\n" in lists
    )
    assert "#   The include folder C:/Users/me/blinky/Drivers/DSP/Inc is on another computer: Drivers/DSP/Inc is taken for it\n" in lists
    assert (tmp_path / "cmake/gcc-arm-none-eabi.cmake").is_file()
    assert core.commands.run("cube.projects") == []
    with pytest.raises(CubeError, match="no project of STM32CubeIDE"):
        core.commands.run("cube.write_cmake")


def test_which_folders_are_such_projects(tmp_path, opened):
    for folder in ("firmware", "boards/disco", "a/b/too_deep", "built", "eclipse"):
        cube_files(tmp_path / folder)
    (tmp_path / "built/CMakeLists.txt").write_text("project(built C)\n")
    (tmp_path / "eclipse/.cproject").write_text("<cproject/>")  # of another IDE
    core = opened(tmp_path)
    assert core.commands.run("cube.projects") == ["firmware", "boards/disco"]
    assert core.commands.run("cube.write_cmake", folder="boards/disco").endswith("are written in boards/disco")
    with pytest.raises(CubeError):
        core.commands.run("cube.write_cmake", folder="../elsewhere")


def test_nothing_is_written_over_a_file_or_through_a_link(tmp_path, opened):
    root, elsewhere = cube_files(tmp_path / "project"), tmp_path / "elsewhere"
    elsewhere.mkdir()
    (root / "cmake").symlink_to(elsewhere)
    core = opened(root)
    with pytest.raises(CubeError, match="nothing is written"):
        core.commands.run("cube.write_cmake")
    (root / "cmake").unlink()
    (root / "cmake").mkdir()
    (root / "cmake/gcc-arm-none-eabi.cmake").write_text("# of CubeMX\n")
    with pytest.raises(CubeError, match="is there already"):
        core.commands.run("cube.write_cmake")
    assert not (root / "CMakeLists.txt").exists() and not list(elsewhere.iterdir())


def test_when_one_file_cannot_be_written_none_is(tmp_path, opened, monkeypatch):
    core, real, full = opened(cube_files(tmp_path)), cube_projects.write_atomic, [True]

    def write(path, text):
        if path.name.endswith(".cmake") and full[0]:
            raise OSError(28, "No space left on device")
        real(path, text)

    monkeypatch.setattr(cube_projects, "write_atomic", write)
    with pytest.raises(CubeError, match="No space left"):
        core.commands.run("cube.write_cmake")
    assert not (tmp_path / "CMakeLists.txt").exists()
    full.clear(), full.append(False)
    assert "are written" in core.commands.run("cube.write_cmake")


def test_a_file_that_comes_in_meanwhile_is_neither_written_over_nor_removed(tmp_path):
    (tmp_path / "cmake").mkdir()
    (tmp_path / "cmake/gcc-arm-none-eabi.cmake").write_text("# of CubeMX\n")
    files = {"CMakeLists.txt": "project(blinky C)\n", "cmake/gcc-arm-none-eabi.cmake": "# made by Candide\n"}
    with pytest.raises(OSError):
        cube_projects.write_all(tmp_path, ".", files)
    assert (tmp_path / "cmake/gcc-arm-none-eabi.cmake").read_text() == "# of CubeMX\n"
    assert not (tmp_path / "CMakeLists.txt").exists()


def test_a_project_that_is_changed_is_read_again(tmp_path, opened):
    core = opened(cube_files(tmp_path))
    assert core.commands.run("cube.projects") == ["."]
    (tmp_path / ".cproject").write_text("<cproject/>")
    assert core.commands.run("cube.projects") == []
