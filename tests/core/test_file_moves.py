import pytest

from candide.core.edits import apply_edits
from candide.core.file_moves import moved, naming_edits


def _after(files, old, new):
    """The texts of the files that change when `old` becomes `new`."""
    edits, _left = naming_edits(files, files.get, old, new)
    by_path = {}
    for edit in edits:
        by_path.setdefault(edit.path, []).append(edit)
    return {path: apply_edits(files[path], some) for path, some in by_path.items()}


@pytest.mark.parametrize(
    "path, expected",
    [("src/a.py", "lib/a.py"), ("src", "lib"), ("src2/a.py", None), ("a/src/b.py", None)],
)
def test_what_a_path_becomes(path, expected):
    assert moved(path, "src", "lib") == expected


def test_an_include_beside_its_header():
    files = {"src/a.hpp": "", "src/a.cpp": '#include <vector>\n#include "a.hpp"\n'}
    assert _after(files, "src/a.hpp", "src/b.hpp") == {"src/a.cpp": '#include <vector>\n#include "b.hpp"\n'}


def test_an_include_from_another_folder_and_one_by_include_folder():
    files = {
        "include/lib/a.hpp": "",
        "src/x.cpp": '#include "../include/lib/a.hpp"\n',
        "src/y.cpp": "  #  include <lib/a.hpp>  // é a.hpp\n",
    }
    assert _after(files, "include/lib/a.hpp", "include/lib/b.hpp") == {
        "src/x.cpp": '#include "../include/lib/b.hpp"\n',
        "src/y.cpp": "  #  include <lib/b.hpp>  // é a.hpp\n",
    }


def test_a_folder_of_headers():
    files = {
        "include/lib/a.hpp": '#include "c.hpp"\n#include "lib/c.hpp"\n',
        "include/lib/c.hpp": "",
        "src/y.cpp": '#include "lib/a.hpp"\n#include "../include/lib/c.hpp"\n',
    }
    assert _after(files, "include/lib", "include/core") == {
        "include/lib/a.hpp": '#include "c.hpp"\n#include "core/c.hpp"\n',
        "src/y.cpp": '#include "core/a.hpp"\n#include "../include/core/c.hpp"\n',
    }


def test_an_include_that_another_file_answers_is_left_alone():
    """Two headers end alike: which one is meant depends on the build."""
    files = {"one/a.hpp": "", "two/a.hpp": "", "two/x.cpp": '#include "a.hpp"\n', "src/y.cpp": '#include "a.hpp"\n'}
    assert _after(files, "one/a.hpp", "one/b.hpp") == {}
    assert _after(files, "two/a.hpp", "two/b.hpp") == {"two/x.cpp": '#include "b.hpp"\n'}


def test_a_comment_is_left_alone():
    files = {"a.hpp": "", "x.cpp": '// #include "a.hpp"\n/*\n#include "a.hpp"\n*/\n'}
    assert _after(files, "a.hpp", "b.hpp") == {}


def test_a_source_in_meson():
    files = {
        "src/a.cpp": "",
        "meson.build": "executable('a', 'src/a.cpp', 'src/aa.cpp')\n",
        "src/meson.build": "s = files('a.cpp', 'src/a.cpp')\n",
    }
    assert _after(files, "src/a.cpp", "src/b.cpp") == {
        "meson.build": "executable('a', 'src/b.cpp', 'src/aa.cpp')\n",
        "src/meson.build": "s = files('b.cpp', 'src/a.cpp')\n",
    }


def test_a_folder_in_meson():
    files = {"src/a.cpp": "", "meson.build": "src = 1\nsubdir('src')\nx = files('src/a.cpp')\n"}
    assert _after(files, "src", "lib") == {"meson.build": "src = 1\nsubdir('lib')\nx = files('lib/a.cpp')\n"}


def test_a_source_and_a_folder_in_cmake():
    files = {
        "src/a.cpp": "",
        "CMakeLists.txt": "set(src 1)\nadd_subdirectory(src)\nadd_library(l src/a.cpp ${CMAKE_CURRENT_SOURCE_DIR}/src/a.cpp my/src/a.cpp)\n",
    }
    assert _after(files, "src/a.cpp", "src/b.cpp") == {
        "CMakeLists.txt": "set(src 1)\nadd_subdirectory(src)\nadd_library(l src/b.cpp ${CMAKE_CURRENT_SOURCE_DIR}/src/b.cpp my/src/a.cpp)\n"
    }
    assert _after(files, "src", "lib") == {
        "CMakeLists.txt": "set(src 1)\nadd_subdirectory(lib)\nadd_library(l lib/a.cpp ${CMAKE_CURRENT_SOURCE_DIR}/lib/a.cpp my/src/a.cpp)\n"
    }


def test_a_file_that_is_not_text_is_passed_over():
    assert naming_edits(["a.hpp", "x.cpp"], lambda _path: None, "a.hpp", "b.hpp") == ([], [])


def test_a_source_moved_to_another_folder_takes_its_includes_along():
    files = {
        "src/a.cpp": '#include "a.hpp"\n#include "deep/d.hpp"\n#include <a.hpp>\n#include "../top.hpp"\n',
        "src/a.hpp": "",
        "src/deep/d.hpp": "",
        "top.hpp": "",
        "meson.build": "x = files('src/a.cpp')\n",
    }
    assert _after(files, "src/a.cpp", "lib/new/a.cpp") == {
        "src/a.cpp": '#include "../../src/a.hpp"\n#include "../../src/deep/d.hpp"\n#include <a.hpp>\n#include "../../top.hpp"\n',
        "meson.build": "x = files('lib/new/a.cpp')\n",
    }


def _left(files, old, new):
    return naming_edits(files, files.get, old, new)[1]


def test_an_include_that_two_headers_could_answer_is_said():
    files = {"one/a.hpp": "", "two/a.hpp": "", "two/x.cpp": '#include "a.hpp"\n', "src/y.cpp": '#include "a.hpp"\n'}
    assert _left(files, "one/a.hpp", "one/b.hpp") == ["src/y.cpp"]
    assert _left(files | {"src/y.cpp": '#include "one/a.hpp"\n'}, "one/a.hpp", "one/b.hpp") == []


def test_a_path_made_of_parts_in_meson():
    files = {"src/in/a.cpp": "", "meson.build": "x = files('src' / 'in' /'a.cpp', 'src/in' / 'a.cpp')\ny = ['src', 'a.cpp']\n"}
    assert _after(files, "src/in/a.cpp", "src/in/b.cpp") == {
        "meson.build": "x = files('src' / 'in' /'b.cpp', 'src/in' / 'b.cpp')\ny = ['src', 'a.cpp']\n"
    }
    assert _after(files, "src/in/a.cpp", "b.cpp")["meson.build"].startswith("x = files('b.cpp', 'b.cpp')\n")
    assert _after(files, "src/in", "src/out")["meson.build"].startswith("x = files('src' / 'out' /'a.cpp', 'src/out' / 'a.cpp')\n")


@pytest.mark.parametrize(
    "path, text, is_said",
    [
        ("meson.build", "x = files(folder / 'a.cpp')\n", True),
        ("meson.build", "foreach n : ['a', 'c']\n  executable(n, n + '.cpp')\nendforeach\n", True),
        ("meson.build", "foreach n : ['a', 'c']\n  executable(n, 'src/@0@.cpp'.format(n))\nendforeach\n", True),
        ("meson.build", "executable('a', 'c.cpp')  # not 'a.cpp'\n", False),
        ("CMakeLists.txt", "add_executable(a ${SOURCES}/a.cpp)\n", True),
        ("CMakeLists.txt", "foreach(n a c)\n  add_executable(${n} ${n}.cpp)\nendforeach()\n", True),
        ("CMakeLists.txt", "add_executable(a c.cpp)  # a.cpp\n", False),
    ],
)
def test_a_source_only_the_user_can_find_in_a_build_file_is_said(path, text, is_said):
    files = {"src/a.cpp": "", path: text}
    assert naming_edits(files, files.get, "src/a.cpp", "src/b.cpp") == ([], [path] if is_said else [])
    assert _left(files | {"a.cpp": ""}, "src/a.cpp", "src/b.cpp") == []  # another file it can mean
