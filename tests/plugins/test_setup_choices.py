import json

from candide.plugins.build_model import Option
from candide.plugins.setup_choices import asks_for, cmake_options, cross_to_begin_with, machine_files, meson_options, toolchain_files

FILES = {
    "meson.build": "project('a')\n",
    "cross/f7.ini": "# the board\n[binaries]\nc = 'arm-none-eabi-gcc'\n[host_machine]\nsystem = 'none'\n",
    "clang.ini": "[binaries]\nc = 'clang'\n",
    "setup.txt": "[things]\nbinaries\n",
    "subprojects/x/cross.ini": "[host_machine]\n",
    "cmake/arm.cmake": "set(CMAKE_SYSTEM_NAME Generic)\n",
    "cmake/tools.cmake": "function(set_it)\nendfunction()\nset(WITH_TOOLS yes CACHE BOOL \"The tools\")\n",
    "CMakeLists.txt": """project(a)
option(WITH_TESTS "Build the tests" ON)
option(WITH_DOCS "Build
the docs")
# option(NOT_THIS "x" ON)
set(LEVEL "fast" CACHE STRING "How" FORCE)
set_property(CACHE LEVEL PROPERTY STRINGS fast slow)
set(HIDDEN 1 CACHE INTERNAL "")
set(PLAIN 3)
option(${NAME}_X "no" ON)
set(LIST a b CACHE STRING "Two")
""",
}


def test_the_machine_files_of_a_project():
    assert machine_files(FILES, FILES.get) == (("clang.ini",), ("cross/f7.ini",))
    assert toolchain_files(FILES, FILES.get) == ("cmake/arm.cmake",)


def test_the_cross_file_a_project_cannot_do_without():
    only = "project('a', 'c')\n\nassert(meson.is_cross_build(), 'libopencm3 must be cross-compiled')\n"
    assert cross_to_begin_with(only, ("cross/f7.ini",)) == "cross/f7.ini"
    assert cross_to_begin_with(only, ("a.ini", "b.ini")) == "" == cross_to_begin_with(only, ())
    assert cross_to_begin_with("project('a')\n# assert(meson.is_cross_build())\nif meson.is_cross_build()\nendif\n", ("a.ini",)) == ""


def test_the_options_cmake_files_declare():
    assert cmake_options(FILES, FILES.get) == (
        Option("WITH_TOOLS", "user", "boolean", True, description="The tools"),
        Option("WITH_TESTS", "user", "boolean", True, description="Build the tests"),
        Option("WITH_DOCS", "user", "boolean", False, description="Build\nthe docs"),
        Option("LEVEL", "user", "combo", "fast", ("fast", "slow"), "How"),
        Option("LIST", "user", "string", "a;b", description="Two"),
    )


def test_unfinished_cmake_calls_are_no_options():
    for text in ("option(", "set(A", "set(CACHE CACHE CACHE", "set(A 1 CACHE", "set_property(CACHE STRINGS)", "option(${A} x ON)"):
        assert cmake_options(["CMakeLists.txt"], lambda _path, text=text: text) == (), text


def test_the_options_meson_tells():
    said = [{"name": "board", "value": "h7", "section": "user", "machine": "any", "choices": ["f7", "h7"], "type": "combo", "description": "Which board"}]
    assert meson_options(json.dumps(said)) == (Option("board", "user", "combo", "h7", ("f7", "h7"), "Which board"),)
    assert meson_options("Traceback") == () and meson_options("{}") == ()


def test_the_values_that_project_gives_them():
    said = json.dumps([{"name": name, "value": value, "section": "core", "type": kind} for name, value, kind in (("werror", False, "boolean"), ("warning_level", "1", "combo"), ("unity_size", 4, "integer"))])
    listed = "project('a', 'c', version: '1',\n  default_options: ['werror=true', 'warning_level=3',\n 'unity_size=8'])\n"
    mapped = "project('a', default_options: {'werror': true, 'warning_level': '3', 'unity_size': 8})"
    for text in (listed, mapped):
        assert [option.value for option in meson_options(said, text)] == [True, "3", 8], text
    assert [option.value for option in meson_options(said, "project('a')\ndefault_options = ['werror=true']")] == [False, "1", 4]


def test_where_a_library_is_asked_for():
    files = {
        "meson.build": "project('a')\n# dependency('fmt')\nfmt = dependency('fmt-x')\nfmt = dependency(\n  'fmt')\n",
        "a/CMakeLists.txt": "find_package(Threads)\nfind_package(HDF5 REQUIRED\n)\npkg_check_modules(ZL REQUIRED zlib)\n",
        "subprojects/b/meson.build": "dependency('zlib')\n",
        "a.txt": "dependency('txt')\n",
    }
    assert asks_for("fmt", files, files.get) == ("meson.build", 3)
    assert asks_for("hdf5", files, files.get) == ("a/CMakeLists.txt", 1) and asks_for("zlib", files, files.get) == ("a/CMakeLists.txt", 3)
    assert asks_for("txt", files, files.get) is None and asks_for("a.b(", files, files.get) is None
