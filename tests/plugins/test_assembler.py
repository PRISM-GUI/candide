"""The assembly of a real project's file, with the compilers there are, and what agents are told of it."""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading

import pytest
from tests_helpers_toolchain import reads_cpp

from candide.core.commands import Commands
from candide.core.code_model import CodeModel, Symbol
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.location import Location, Position, Range
from candide.core.panels import Panels
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder, Workspace
from candide.plugins import assembly
from candide.plugins.assembly import Asked, Assembler, NoAssembly, Stop, installed_compilers

SOURCE = """#include "twice.hpp"
#include <vector>

static int area(int w, int h) {
    return w / h;
}

int total(int w, int n) {
    int s = 0;
    for (int i = 0; i < n; ++i)
        s += area(w, i + 1);
    return s;
}

template <class T> T unused(T x) {
    return x;
}

int four(int x) {
    return twice(twice(x));
}
"""
HEADER = "#pragma once\ntemplate <class T>\ninline T twice(T x) {\n    return x + x;\n}\n"
LISTS = """cmake_minimum_required(VERSION 3.20)
project(demo CXX)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
add_library(shapes STATIC src/shapes.cpp)
target_compile_options(shapes PRIVATE -O2 -save-temps -fstack-usage)
"""
COMPILERS = [name for name in ("g++", "clang++") if shutil.which(name)]
needs_compiler = pytest.mark.skipif(not COMPILERS, reason="no compiler")
_FIND_LLVM_MCA = assembly._llvm_mca


@pytest.fixture(autouse=True)
def without_llvm_mca(monkeypatch):
    """The notes are the same on a machine that has it."""
    monkeypatch.setattr(assembly, "_llvm_mca", lambda _project: None)


def _core(root):
    workspace, languages = Workspace(root), Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    return Core(workspace, documents, CodeModel(documents), Facts(None), Panels(), Commands(), languages)


def _project(root, compiler="g++", flags="-O2"):
    (root / "src").mkdir()
    (root / "build").mkdir()
    (root / "src" / "shapes.cpp").write_text(SOURCE)
    (root / "src" / "twice.hpp").write_text(HEADER)
    _command(root, f"{shlex.quote(compiler)} {flags} -o shapes.o -c ../src/shapes.cpp")
    Trust().trust(root)
    core = _core(root)
    core.workspace.active_build = BuildFolder(root / "build", "build", root / "build" / "compile_commands.json", [])
    return core, Assembler(core)


def _command(root, command):
    entry = {"directory": str(root / "build"), "file": "../src/shapes.cpp", "command": command}
    (root / "build" / "compile_commands.json").write_text(json.dumps([entry]))


def _asked(first, last=None, text=SOURCE, **more):
    return Asked("src/shapes.cpp", text, first, last or first, **more)


def _files(folder):
    return {path: path.stat().st_mtime_ns for path in folder.rglob("*")}


@needs_compiler
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_function_and_where_its_instructions_come_from(tmp_path, compiler):
    _core_, assembler = _project(tmp_path, compiler)
    if not reads_cpp(compiler):
        pytest.skip(f"{compiler} cannot compile a file that includes this machine's C++ library")
    before = _files(tmp_path)
    answer = assembler.compile(_asked(9))
    file = str((tmp_path / "src" / "shapes.cpp").resolve())
    assert answer.listing.text.startswith("total(int, int):") and answer.said == f"{compiler} -O2" and answer.note == ""
    assert answer.listing.rows_of((file, 11)) and answer.listing.instructions > 5
    assert _files(tmp_path) == before


@needs_compiler
@pytest.mark.skipif(shutil.which("cmake") is None, reason="needs cmake")
@pytest.mark.skipif(os.name == "nt", reason="CMake's generator on Windows is Visual Studio: it writes no compile commands, and these flags are GCC's")
def test_a_cmake_project_whose_flags_write_files_gets_none(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "shapes.cpp").write_text(SOURCE)
    (tmp_path / "src" / "twice.hpp").write_text(HEADER)
    (tmp_path / "CMakeLists.txt").write_text(LISTS)
    build = tmp_path / "build"
    subprocess.run(["cmake", "-S", tmp_path, "-B", build], check=True, capture_output=True)
    Trust().trust(tmp_path)
    core = _core(tmp_path)
    core.workspace.active_build = BuildFolder(build, "build", build / "compile_commands.json", [])
    before = _files(tmp_path)
    assert "total(int, int):" in Assembler(core).compile(_asked(9)).listing.text
    assert _files(tmp_path) == before


@needs_compiler
def test_the_text_being_typed_is_what_is_compiled_and_its_errors_name_the_file(tmp_path):
    _core_, assembler = _project(tmp_path)
    typed = SOURCE.replace("return s;", "return s + 4242;")
    assert "4242" in assembler.compile(_asked(9, text=typed)).listing.text
    with pytest.raises(NoAssembly) as problem:
        assembler.compile(_asked(9, text=SOURCE.replace("return s;", "return z;")))
    assert str(problem.value).startswith("src/shapes.cpp:12:") and "error:" in str(problem.value)


@needs_compiler
def test_an_inline_function_shows_where_it_is_inlined(tmp_path):
    _core_, assembler = _project(tmp_path)
    answer = assembler.compile(_asked(4, 6, function=True))
    assert answer.note == "It has no assembly of its own: it is inlined in total(int, int)."
    assert answer.listing.text.startswith("total(int, int):")
    assert assembler.compile(_asked(5)).note == answer.note  # and when nothing knows it is a function
    nothing = assembler.compile(_asked(15, 17, function=True))
    assert nothing.listing.text == "" and "only compiled where it is used" in nothing.note


@needs_compiler
def test_a_header_is_compiled_in_a_file_that_includes_it(tmp_path):
    core, assembler = _project(tmp_path)
    with pytest.raises(NoAssembly, match="nor a file that includes it"):
        assembler.compile(Asked("src/twice.hpp", HEADER, 2, 5, function=True))
    core.module_map = type("Map", (), {"uses": lambda _self: [("src/shapes.cpp", "src/twice.hpp"), ("src/twice.hpp", "src/shapes.cpp")]})()
    answer = assembler.compile(Asked("src/twice.hpp", HEADER, 2, 5, function=True))
    assert ("inlined in four(int)" in answer.note or sys.platform == "darwin") and "Compiled in src/shapes.cpp" in answer.note and answer.source == "src/shapes.cpp"


@needs_compiler
def test_another_level_other_flags_another_compiler(tmp_path):
    _core_, assembler = _project(tmp_path, flags="-O0 -DA")
    plain, better = assembler.compile(_asked(9)), assembler.compile(_asked(9, level="-O2"))
    assert "not optimised" in plain.said and "-O2" in better.said
    assert "area" in plain.listing.text and "area" not in better.listing.text
    more = assembler.compile(_asked(9, text=SOURCE.replace("int s = 0;", "int s = EXTRA;"), more=("-DEXTRA=777", "-o", str(tmp_path / "x.s"))))
    assert "777" in more.listing.text and not (tmp_path / "x.s").exists()
    with pytest.raises(NoAssembly, match="no-such-compiler is not installed"):
        assembler.compile(_asked(9, compiler="no-such-compiler"))
    last = assembler.compile(_asked(9, level="-O2", more=("-O0",)))
    assert "not optimised" in last.said and "area" in last.listing.text  # what is typed has the last word
    if len(COMPILERS) == 2:
        if not reads_cpp("clang++"):
            pytest.skip("clang++ cannot compile a file that includes this machine's C++ library")
        assert assembler.compile(_asked(9, compiler="clang++")).said.startswith("clang++")
        assert set(COMPILERS) <= set(installed_compilers("a.cpp")) or sys.platform == "darwin"  # its g++ is clang++: one of the two is listed


def test_nothing_is_compiled_in_a_folder_that_is_not_trusted(tmp_path):
    core, assembler = _project(tmp_path)
    Trust().distrust(tmp_path)
    core.runner.run = None
    with pytest.raises(NoAssembly, match="trust this folder"):
        assembler.compile(_asked(9))
    assert core.commands.run("code.assembly", path="src/shapes.cpp", line=9).startswith("unavailable: compiling runs")


def test_without_a_build_folder_it_is_said(tmp_path):
    core, assembler = _project(tmp_path)
    core.workspace.active_build = None
    for made in tmp_path.rglob("compile_commands.json"):  # one that a script left would do
        made.unlink()
    with pytest.raises(NoAssembly, match="set up a build folder"):
        assembler.compile(_asked(9))


@pytest.mark.skipif(os.name == "nt", reason="a script as a compiler")
def test_a_compile_that_nobody_waits_for_ends(tmp_path):
    slow = tmp_path / "slow++"
    slow.write_text(f"#!{sys.executable}\nimport time\nprint('here', flush=True)\ntime.sleep(60)\n")
    slow.chmod(0o755)
    _core_, assembler = _project(tmp_path, compiler=str(slow))
    stop, said = Stop(), []

    def compile_it():
        with pytest.raises(NoAssembly) as problem:
            assembler.compile(_asked(9), stop)
        said.append(str(problem.value))

    thread = threading.Thread(target=compile_it)
    thread.start()
    threading.Timer(0.5, stop).start()
    thread.join(10)
    assert said == ["stopped"]


@pytest.mark.skipif(os.name == "nt", reason="a script as a compiler")
@pytest.mark.parametrize("flags", ["", "-fplugin=mine.so", "-fmodule-mapper=|./mine", "-Wp,-fplugin=mine.so", "-Xclang -load -Xclang mine.so", "-B.", "@hidden.rsp"])
def test_an_agent_gets_nothing_run_but_an_installed_compiler(tmp_path, flags):
    ran = tmp_path / "ran"
    mine = tmp_path / "g++"
    mine.write_text(f"#!/bin/sh\ntouch '{ran}'\n")
    mine.chmod(0o755)
    core, assembler = _project(tmp_path, compiler="g++" if flags else str(mine), flags=flags)
    (tmp_path / "build" / "hidden.rsp").write_text("-fplugin=mine.so")
    core.runner.run = lambda *_args, **_more: ran.touch()
    said = core.commands.run("code.assembly", path="src/shapes.cpp", line=9)
    assert said.startswith("unavailable: ") and not ran.exists()


@pytest.mark.skipif(os.name == "nt", reason="a script as a compiler")
def test_a_changed_command_does_not_run_by_itself(tmp_path):
    mine, ran = tmp_path / "g++", []
    mine.write_text("#!/bin/sh\nexit 1\n")
    mine.chmod(0o755)
    core, assembler = _project(tmp_path, compiler=str(mine))
    run = core.runner.run
    core.runner.run = lambda argv, *args, **more: (ran.append(argv[0]), run(argv, *args, **more))[1]

    def compiled(**how):
        with pytest.raises(NoAssembly) as said:
            assembler.compile(_asked(9, **how))
        return str(said.value)

    assert "choose Show Assembly" in compiled(again=True) and ran == []
    assert "Show Assembly" not in compiled() and "Show Assembly" not in compiled(again=True)
    assert ran == [str(mine)] * 2
    mine.write_text("#!/bin/sh\n: another\nexit 1\n")
    assert "choose Show Assembly" in compiled(again=True)
    compiled()
    assert "choose Show Assembly" in compiled(again=True, more=("-fplugin=x",))
    assert len(ran) == 3


@needs_compiler
def test_agents_read_the_function_at_a_line_with_a_limit(tmp_path):
    core, _assembler = _project(tmp_path)
    said = core.commands.run("code.assembly", path="src/shapes.cpp", line=9)
    assert said.startswith("g++ -O2\n") and "total(int, int):" in said and "\n    11 |     " in said
    short = core.commands.run("code.assembly", path="src/shapes.cpp", line=9, level="-O3", limit=3).splitlines()
    assert short[0] == "g++ -O3" and len(short) == 5 and short[-1].startswith("... and ")
    assert core.commands.run("code.assembly", path="../x.cpp", line=1).startswith("unavailable: ../x.cpp is not in the project")
    assert not next(info for info in core.commands.list() if info.name == "code.assembly").mutating


@needs_compiler
def test_the_language_server_tells_which_lines_are_the_function(tmp_path):
    core, assembler = _project(tmp_path)
    span = Range(Position(3, 0), Position(5, 1))

    class Server:
        def document_symbols_async(self, _path):
            import concurrent.futures
            answer = concurrent.futures.Future()
            answer.set_result([Symbol("area", "function", Location("src/shapes.cpp", span), extent=span)])
            return answer

    core.code_model.document_symbols_async = Server().document_symbols_async
    asked = assembler.asked_at("src/shapes.cpp", 5)
    assert (asked.first, asked.last, asked.function) == (4, 6, True)


def _runs(argv, folder, on_line):
    done = subprocess.run(argv, cwd=folder, capture_output=True, text=True)
    for line in (done.stdout + done.stderr).splitlines():
        on_line(line)
    return done.returncode == 0


@pytest.mark.skipif("clang++" not in COMPILERS, reason="needs clang")
@pytest.mark.parametrize("compiler", COMPILERS)
def test_what_clang_does_while_it_compiles(tmp_path, compiler):
    if not reads_cpp("clang++"):
        pytest.skip("clang cannot compile a file that includes this machine's C++ library")
    _core_, assembler = _project(tmp_path, compiler, "-O2 -DX=1 -save-temps -fno-gnu-unique" if compiler == "g++" else "-O2 -DX=1")
    before = _files(tmp_path)
    made, command = assembler.times("src/shapes.cpp", _runs)
    names = [event["args"]["detail"] for event in json.loads(made)["traceEvents"] if event["name"] == "Source" and "args" in event]
    assert any(name.endswith("/vector") for name in names) and command == "clang++ -O2"
    assert _files(tmp_path) == before


@pytest.mark.skipif("clang++" not in COMPILERS, reason="needs clang")
def test_a_file_clang_refuses_is_not_timed(tmp_path):
    _core_, assembler = _project(tmp_path)
    (tmp_path / "src" / "shapes.cpp").write_text("int f() { return z; }\n")
    with pytest.raises(NoAssembly, match="src/shapes.cpp:1:.*undeclared"):
        assembler.times("src/shapes.cpp", _runs)
    _command(tmp_path, "g++ -fplugin=./x.so -o shapes.o -c ../src/shapes.cpp")
    with pytest.raises(NoAssembly, match="may run something else"):
        assembler.times("src/shapes.cpp", _runs)


def test_without_clang_nothing_is_timed(tmp_path, monkeypatch):
    _core_, assembler = _project(tmp_path)
    monkeypatch.setattr("candide.core.programs.find", lambda name, outside=(): None)
    with pytest.raises(NoAssembly, match="only clang says"):
        assembler.times("src/shapes.cpp", _runs)


LOOPS = """#define SQUARE(x) ((x) * (x))
static float half(float x) { return x / 2; }
void scale(float* a, const float* b, int n) {
    // a comment
    for (int i = 0; i < n; ++i)
        a[i] = half(b[i]) * SQUARE(3);
}
int find(const int* a, int n, int what) {
    for (int i = 0; i < n; ++i)
        if (a[i] == what) return i;
    return -1;
}
"""


@pytest.mark.parametrize("compiler", COMPILERS)
def test_the_macros_replaced_and_what_the_optimizer_did(tmp_path, compiler):
    _core_of, assembler = _project(tmp_path, compiler, "-O3")
    ask = lambda view, first, last, **more: assembler.compile(Asked("src/shapes.cpp", LOOPS, first, last, view=view, **more))  # noqa: E731
    macros = ask("macros", 3, 7)
    assert macros.listing.text.split("\n")[1:3] == ["    for (int i = 0; i < n; ++i)", "        a[i] = half(b[i]) * ((3) * (3));"]
    assert [place[1] for place in macros.listing.places] == [3, 5, 6, 7]
    done = ask("optimizer", 3, 7).listing.text
    assert "5: for (int i = 0; i < n; ++i)\n" in done and "vectorized" in done and re.search(r"\u2713 \S*half\S* is inlined", done)  # clang names it for Visual C++ on Windows: docs/unfinished.md
    assert done.count("\u2713") >= 2 and "find" not in done
    refused = ask("optimizer", 8, 12).listing.text
    assert "\u2717" in refused and "vectoriz" in refused.partition("\u2717")[2]
    assert "Nothing of these lines" in ask("macros", 4, 4, function=True).note and ask("macros", 4, 4).listing.text.count("\n") > 8


@needs_compiler
def test_what_is_not_optimized_is_shown_as_if_it_were(tmp_path):
    _core_of, assembler = _project(tmp_path, COMPILERS[0], "-O0")
    answer = assembler.compile(Asked("src/shapes.cpp", LOOPS, 3, 7, view="optimizer"))
    assert answer.note.startswith("The project does not optimize here: this is with -O2.") and "-O2" in answer.said
    told = assembler.for_agent("src/shapes.cpp", 6, view="macros")
    assert "return" in told


SUMS = """float sum(const float* x, int n) {
    float s = 0;
    for (int i = 0; i < n; ++i)
        s += x[i];
    return s;
}
"""


@needs_compiler
@pytest.mark.skipif(_FIND_LLVM_MCA(None) is None, reason="needs llvm-mca")
@pytest.mark.parametrize("compiler", COMPILERS)
def test_how_many_cycles_a_loop_takes(tmp_path, monkeypatch, compiler):
    monkeypatch.setattr(assembly, "_llvm_mca", _FIND_LLVM_MCA)
    _core_, assembler = _project(tmp_path, compiler)
    answer = assembler.compile(_asked(1, 6, text=SUMS))
    rows = answer.listing.text.split("\n")
    turns = [rows[row] for row, note in answer.listing.notes if "waits for the turn before" in note]
    assert turns and all(row.endswith(":") for row in turns), (answer.note, answer.listing.text, answer.listing.notes)
    assert any("add" in rows[row] and note.endswith(" cycles") for row, note in answer.listing.notes)
    assert answer.note.startswith("Cycles: llvm-mca's estimate for ")
    (tmp_path / "src" / "shapes.cpp").write_text(SUMS)
    assert "a turn: waits" in assembler.for_agent("src/shapes.cpp", 1)


@needs_compiler
def test_an_llvm_mca_that_fails_leaves_the_assembly(tmp_path, monkeypatch):
    monkeypatch.setattr(assembly, "_llvm_mca", lambda _project: sys.executable)
    answer = _project(tmp_path)[1].compile(_asked(1, 6, text=SUMS))
    assert answer.listing.instructions and not answer.listing.notes
    assert answer.note.startswith("No cycles for its loops: ")


@pytest.mark.parametrize("machine, flags, said", [
    ("arm-none-eabi", ["-mcpu=cortex-m7", "-mthumb"], ["-mtriple=thumb-none-eabi", "-mcpu=cortex-m7"]),
    ("here-linux-gnu", ["-march=native"], []),
    ("here-linux-gnu", ["-march=x86-64-v3"], []),
    ("x86_64-linux-gnu", ["-march=znver4"], ["-mtriple=x86_64-linux-gnu", "-mcpu=znver4"]),
    ("riscv32-esp-elf", ["-march=rv32imc"], ["-mtriple=riscv32-esp-elf", "-mcpu=generic"]),
    ("aarch64-linux-gnu", ["-mcpu=neoverse-n1+crypto"], ["-mtriple=aarch64-linux-gnu", "-mcpu=neoverse-n1"]),
])
def test_the_processor_compiled_for(monkeypatch, machine, flags, said):
    monkeypatch.setattr(assembly.platform, "machine", lambda: "here")
    assert assembly._processor(machine, flags) == said


@pytest.mark.parametrize("machine, is_thumb", [
    ("arm-none-eabi", True), ("armv7em-none-eabi", True), ("thumbv7em-none-eabi", True),
    ("arm64-apple-darwin25.0.0", False), ("arm64e-apple-darwin", False), ("aarch64-linux-gnu", False),
    ("x86_64-linux-gnu", False),
])
def test_only_a_32_bit_arm_is_read_as_thumb(machine, is_thumb):
    """A Mac's arm64 is 64-bit: `.syntax unified` and `.thumb` are unknown to it, and llvm-mca read nothing."""
    assert assembly._is_arm32(machine) is is_thumb
