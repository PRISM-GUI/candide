"""Programs watched for wrong uses of memory: what they are built and run with, then the real compilers, Meson, CMake and valgrind."""

import functools
import os
import shlex
import shutil
import subprocess
import sys

import pytest

from candide.core import memory_checks
from candide.core.core import open_workspace
from candide.core.memory_checks import MemoryChecks
from candide.core.trust import Trust
from candide.plugins.setup_choices import options_given

LIBRARY = """#include "list.h"
int first(const int* values) { return values[0]; }
int freed() {
    int* values = new int[4]{1, 2, 3, 4};
    delete[] values;
    return first(values);
}
int shifted(int by) { return 1 << by; }
"""
MAIN = """#include "list.h"
#include <chrono>
#include <cstring>
#include <thread>
int count = 0;
int main(int argc, char** argv) {
    const char* what = argc > 1 ? argv[1] : "";
    if (!std::strcmp(what, "freed")) return freed() > 5;
    if (!std::strcmp(what, "shifted")) return shifted(38 + argc) > 1 << 30;
    if (!std::strcmp(what, "race")) {
        std::thread a([] { ++count; });
        std::this_thread::sleep_for(std::chrono::milliseconds(200));
        ++count;
        a.join();
    }
    return 0;
}
"""
MESON = """project('lists', 'cpp', default_options: ['cpp_std=c++17'])
lists = static_library('lists', 'src/list.cpp', include_directories: 'src')
prog = executable('prog', 'src/main.cpp', include_directories: 'src', link_with: lists, dependencies: dependency('threads'))
foreach what : ['good', 'freed', 'shifted', 'race']
  test(what, prog, args: [what])
endforeach
"""
CMAKE = """cmake_minimum_required(VERSION 3.20)
project(lists CXX)
enable_testing()
option(FAST "Faster" OFF)
find_package(Threads REQUIRED)
add_library(lists STATIC src/list.cpp)
add_executable(prog src/main.cpp)
target_link_libraries(prog lists Threads::Threads)
foreach(what good freed shifted race)
  add_test(NAME ${what} COMMAND prog ${what})
endforeach()
"""


def _compiler() -> list[str]:
    """The C++ compiler Meson and CMake build with: the user's CXX (Homebrew's g++ on some Macs), else c++."""
    return shlex.split(os.environ.get("CXX", "")) or ["c++"]


@functools.cache
def _is_apple_clang() -> bool:
    if sys.platform != "darwin" or not shutil.which(_compiler()[0]):
        return False
    return "clang" in subprocess.run([*_compiler(), "--version"], capture_output=True, text=True).stdout


def _freed(names_inlined: bool) -> tuple[str, int, str]:
    """Where the freed memory is read: in first(), inlined into freed(), where the report names what is inlined."""
    return ("src/list.cpp", 2 if names_inlined else 6, "memory used after it was freed (heap-use-after-free, read of 4 bytes)")


SHIFTED = ("src/list.cpp", 8, "shift exponent 40 is too large for 32-bit type 'int'")


def test_what_a_watched_program_is_built_with(monkeypatch):
    assert memory_checks.compiler_flags("memory", "linux") == "-O1 -fsanitize=address,undefined -fno-omit-frame-pointer"
    assert memory_checks.compiler_flags("threads", "darwin") == "-O1 -fsanitize=thread -fno-omit-frame-pointer"
    assert memory_checks.compiler_flags("memory", "win32") == "/fsanitize=address"
    for kind, platform in (("threads", "win32"), ("speed", "linux")):
        with pytest.raises(ValueError):
            memory_checks.sanitizer(kind, platform)


def test_what_it_is_told_but_for_what_the_user_says():
    checks = MemoryChecks()
    assert checks.environment(environ={}) == {"UBSAN_OPTIONS": "print_stacktrace=1", "TSAN_OPTIONS": "second_deadlock_stack=1"}
    assert checks.environment(stops=True, environ={"TSAN_OPTIONS": "x"}) == {"UBSAN_OPTIONS": "print_stacktrace=1:halt_on_error=1"}
    checks.leaks_refused = True
    assert checks.environment(environ={})["ASAN_OPTIONS"] == "detect_leaks=0"


def test_the_options_a_meson_folder_was_given():
    kept = "[options]\nbuildtype = debug\nsdl3:werror = false\ncpp_args = ['-DA=1', '-DB=%d']\n\n[properties]\nnative_file = ['a.ini']\n"
    assert options_given(kept) == {"buildtype": "debug", "sdl3:werror": "false", "cpp_args": "['-DA=1', '-DB=%d']"}
    assert options_given("") == options_given("nonsense") == {}


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("CCACHE_DISABLE", "1")  # it may give what an earlier test compiled, whose debug information names that one's folder
    root = tmp_path / "a list"
    (root / "src").mkdir(parents=True)
    (root / "src/list.h").write_text("#pragma once\nint freed();\nint shifted(int by);\n")
    (root / "src/list.cpp").write_text(LIBRARY)
    (root / "src/main.cpp").write_text(MAIN)
    Trust().trust(root)
    return root


@pytest.fixture
def opened(project):
    cores = []

    def open_it(file, text):
        (project / file).write_text(text)
        cores.append(open_workspace(project))
        return cores[-1]

    yield open_it
    for core in cores:
        core.close()


def _sanitizes(kind: str) -> bool:
    """A compiler may come without the libraries of its sanitizers."""
    if sys.platform == "win32" or not shutil.which(_compiler()[0]):
        return False
    made = subprocess.run([*_compiler(), "-x", "c++", "-", f"-fsanitize={memory_checks.SANITIZERS[kind]}", "-o", "/dev/null"], input=b"int main() {}", capture_output=True)
    return made.returncode == 0


def _said(core, source):
    return sorted((fact.location.path, fact.location.range.start.line + 1, fact.message) for fact in core.facts.all("diagnostic") if fact.source == source)


@pytest.mark.parametrize("system, file, text, options", [
    ("meson", "meson.build", MESON, ["cpp_std=c++20"]), ("cmake", "CMakeLists.txt", CMAKE, ["FAST=ON", "CMAKE_CXX_FLAGS=-DMINE=1"]),
], ids=["meson", "cmake"])
def test_the_tests_run_watched_in_a_folder_of_their_own(opened, project, system, file, text, options):
    if not _sanitizes("memory") or not shutil.which(system) or not shutil.which("ninja"):
        pytest.skip(f"needs {system}, ninja and the sanitizers")
    core = opened(file, text)
    run = core.commands.run
    assert run(f"{system}.setup", name="build", options=options).exit_code == 0
    result = run(f"{system}.find_errors")
    assert (result.exit_code != 0, sorted(result.failed_tests)) == (True, ["freed", "shifted"]), result
    assert core.workspace.active_build.name == "build-memory"
    assert core.facts.query("select * from runs where source = 'meson.test'") == []  # its times are no news of the project
    given = {option.name: str(option.value) for option in run(f"{system}.model").options}
    assert given.get("cpp_std", "c++20") == "c++20" and given.get("FAST", "True") == "True" and "-DMINE=1" in given.get("CMAKE_CXX_FLAGS", "-DMINE=1")
    said = _said(core, "build.failures")
    # an older Apple clang's report (atos) names no inlined function; a recent one's and GCC's do, also on a Mac
    freed_line = next((line for _path, line, told in said if told.startswith("freed")), None)
    names_inlined = not _is_apple_clang() or freed_line == _freed(True)[1]
    assert said == [(path, line, f"{test}: {told}") for test, (path, line, told) in (("freed", _freed(names_inlined)), ("shifted", SHIFTED))]
    freed = next(fact for fact in core.facts.all("diagnostic") if fact.message.startswith("freed"))
    inlined = ["src/list.cpp:6:1: called from here"] if names_inlined else []
    assert freed.data["notes"][: len(inlined)] == inlined and freed.data["notes"][-3:] == [
        "src/main.cpp:8:1: called from here", "src/list.cpp:5:1: freed here, in freed()", "src/list.cpp:4:1: allocated here, in freed()",
    ]
    (project / "src/list.cpp").write_text(LIBRARY.replace("    delete[] values;\n    return first(values);", "    int one = first(values);\n    delete[] values;\n    return one;").replace("1 << by", "by"))
    result = run(f"{system}.find_errors")
    assert (result.exit_code, result.failed_tests, _said(core, "build.failures")) == (0, (), [])


def test_a_race_between_threads(opened):
    if not _sanitizes("threads") or not shutil.which("meson") or not shutil.which("ninja"):
        pytest.skip("needs meson, ninja and ThreadSanitizer")
    core = opened("meson.build", MESON)
    assert core.commands.run("meson.find_errors", kind="threads").failed_tests in (("freed", "race"), ("race",))  # a Mac's does not look at freed memory
    [*_freed, (path, line, said)] = _said(core, "build.failures")
    assert (path, line in (11, 13), said) == ("src/main.cpp", True, "race: two threads use the same memory at once, and one writes (data race)")


def test_a_program_under_valgrind(opened):
    if sys.platform != "linux" or not all(map(shutil.which, ("valgrind", "meson", "ninja", "c++"))):
        pytest.skip("needs meson, ninja and valgrind")
    core = opened("meson.build", MESON)
    assert core.commands.run("meson.setup", name="build").exit_code == 0
    core.commands.run("run.set_options", program="target:prog", arguments="freed")
    assert "99" in core.commands.run("run.find_errors", target="prog")
    assert _said(core, "run.memory") == [("src/list.cpp", 2, "Invalid read of size 4")]
    core.commands.run("run.set_options", program="target:prog", arguments="good")
    core.commands.run("run.target", target="prog")
    assert _said(core, "run.memory") == []


def test_one_test_under_valgrind(opened):
    if sys.platform != "linux" or not all(map(shutil.which, ("valgrind", "meson", "ninja", "c++"))):
        pytest.skip("needs meson, ninja and valgrind")
    core = opened("meson.build", MESON)
    assert core.commands.run("meson.setup", name="build").exit_code == 0
    assert "99" in core.commands.run("run.find_test_errors", name="freed")
    assert _said(core, "run.memory") == [("src/list.cpp", 2, "Invalid read of size 4")]
    assert "no test" in core.commands.run("run.find_test_errors", name="nope").lower()


def test_without_valgrind_it_says_what_to_do(opened, tmp_path, monkeypatch):
    core = opened("notes.txt", "")
    monkeypatch.setenv("PATH", str(tmp_path))
    assert "Set Up Tools" in core.commands.run("run.find_errors", target="prog")
