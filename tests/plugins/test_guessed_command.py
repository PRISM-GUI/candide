"""The command clangd is told for a file that no build compiles."""

import pytest

from candide.plugins.guessed_command import guessed


def _words(root, path, files=()):
    command = guessed(root, path, files)
    return None if command is None else command["compilationCommand"][:-1]


def test_the_include_folders_above_the_file_are_looked_in_nearest_first(tmp_path):
    for name in ("include", "part/include", "other/include"):
        (tmp_path / name).mkdir(parents=True)
    assert _words(tmp_path, "part/src/a.cc") == ["clang++", f"-I{tmp_path / 'part/include'}", f"-I{tmp_path / 'include'}", "-x", "c++"]
    assert guessed(tmp_path, "a.c", ())["compilationCommand"][-3:] == ["-x", "c", str(tmp_path / "a.c")]


@pytest.mark.parametrize(("files", "language"), [(["a.h", "b.cpp"], "c++-header"), (["a.h", "b.c"], "c-header")])
def test_a_header_of_c_is_told_by_the_files_beside_it(tmp_path, files, language):
    (tmp_path / "include").mkdir()
    assert _words(tmp_path, "include/a.h", files)[-1] == language


def test_nothing_is_said_when_clangd_finds_a_command_itself_or_there_is_no_such_folder(tmp_path):
    assert guessed(tmp_path, "src/a.cpp", ()) is None
    (tmp_path / "include").mkdir()
    (tmp_path / "compile_flags.txt").write_text("-DX")
    assert guessed(tmp_path, "src/a.cpp", ()) is None
