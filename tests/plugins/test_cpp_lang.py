import importlib.metadata
import json
import os
import shutil
import time
import types

import pytest

from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Language, Languages, Server
from candide.core.location import Location, Position, Range
from candide.core.panels import Panels
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder, Workspace
from candide.plugins import module_map
from candide.plugins.build_compilers import _is_foreign
from candide.plugins.cpp_lang import CppLanguage, _arguments, _without_what_follows, activate

needs_clangd = pytest.mark.skipif(shutil.which("clangd") is None, reason="no clangd")

BAD = "int main() { return undefined_name; }\n"
NEEDS_FLAG = "int value = FROM_THE_BUILD;\n"
DEFS = "int f() { return 1; }\nint g() { return f(); }\n"


def _core(root, languages=None):
    workspace = Workspace(root)
    languages = languages or Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    return Core(
        workspace,
        documents,
        CodeModel(documents),
        Facts(None),
        Panels(),
        Commands(),
        languages,
    )


@pytest.fixture
def core(tmp_path):
    instance = _core(tmp_path)
    teardown = activate(instance)
    yield instance
    teardown()


def _wait(predicate, timeout: float = 30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.1)
    return None


def _build_folder(root, name, define):
    build = root / name
    build.mkdir()
    commands = [
        {
            "directory": str(build),
            "file": str(root / "a.cpp"),
            "arguments": ["c++", f"-D{define}", "-c", str(root / "a.cpp")],
        }
    ]
    (build / "compile_commands.json").write_text(json.dumps(commands))
    return BuildFolder(
        path=build,
        name=name,
        compile_commands=build / "compile_commands.json",
        python_paths=[],
    )


def test_cpp_files_and_headers_are_cpp():
    languages = Languages.load_builtin()

    for name in ("a.c", "a.cc", "a.cpp", "a.cxx", "a.h", "a.hh", "a.hpp"):
        assert languages.for_path(name).name == "cpp", name


def test_the_plugin_is_an_entry_point():
    names = {
        entry_point.name
        for entry_point in importlib.metadata.entry_points(group="candide.plugins")
    }

    assert "cpp" in names


@needs_clangd
@pytest.mark.timeout(90)
def test_opening_a_file_fills_diagnostic_facts(core, tmp_path):
    (tmp_path / "a.cpp").write_text(BAD)

    core.documents.open("a.cpp")

    facts = _wait(lambda: core.facts.of("a.cpp", "diagnostic"))
    assert facts, "no diagnostics"
    assert facts[0].source == "lsp:cpp"
    assert facts[0].data["severity"] == "error" and facts[0].data["code"]
    assert "undefined_name" in facts[0].message


@needs_clangd
@pytest.mark.timeout(90)
def test_definition_goes_through_the_code_model(core, tmp_path):
    (tmp_path / "a.cpp").write_text(DEFS)
    core.documents.open("a.cpp")
    call = Location("a.cpp", Range(Position(1, 17), Position(1, 17)))

    found = _wait(lambda: core.code_model.definition(call))

    assert found, "no definition"
    assert found[0].range.start.line == 0


@needs_clangd
@pytest.mark.timeout(90)
def test_the_flags_come_from_the_active_build_folder(core, tmp_path):
    (tmp_path / "a.cpp").write_text(NEEDS_FLAG)
    core.documents.open("a.cpp")

    def undeclared():
        return [
            fact
            for fact in core.facts.of("a.cpp", "diagnostic")
            if "FROM_THE_BUILD" in fact.message
        ]

    assert _wait(undeclared), "the name was known without the build's flags"

    core.workspace.set_active_build(
        _build_folder(tmp_path, "builddir", "FROM_THE_BUILD=1")
    )

    assert _wait(lambda: not undeclared()), "the build folder's flags were not used"


@needs_clangd
@pytest.mark.timeout(90)
def test_a_header_that_a_build_made_is_seen(core, tmp_path):
    """As those of GLib: clangd does not look for it again by itself."""
    (tmp_path / "there.h").write_text('#include "made.h"\n')
    (tmp_path / "a.cpp").write_text('#include "there.h"\nint main() { return MADE; }\n')
    core.documents.open("a.cpp")
    errors = lambda: {fact.message.split("\n")[0] for fact in core.facts.of("a.cpp", "diagnostic") if (fact.data or {}).get("severity") == "error"}  # noqa: E731
    assert _wait(errors)
    run = core.output.start("ninja -C b", "build")
    (tmp_path / "made.h").write_text("#define MADE 1\n")
    time.sleep(1.0)
    assert errors()
    core.output.finish(run, "done", "ok")
    assert _wait(lambda: not errors())


def test_a_missing_clangd_is_one_status_line(tmp_path):
    languages = Languages(
        [
            Language(
                "cpp",
                ["*.cpp"],
                "cpp",
                servers=[Server("clangd", ["no-such-clangd-here"])],
            )
        ]
    )
    core = _core(tmp_path, languages)
    statuses = []
    core.set_status = statuses.append
    teardown = activate(core)
    try:
        (tmp_path / "a.cpp").write_text(BAD)
        core.documents.open("a.cpp")
        core.documents.change("a.cpp", NEEDS_FLAG)

        assert len(statuses) == 1
        assert statuses[0] == "clangd not found \u2014 run Install Language Server"
        assert core.code_model.definition(
            Location("a.cpp", Range(Position(0, 0), Position(0, 0)))
        ) == []
    finally:
        teardown()


@needs_clangd
def test_options_of_another_compiler_are_no_problem_of_the_file(core, tmp_path):
    text = "int main() { return undefined_name; }\n"
    (tmp_path / "a.cpp").write_text(text)
    build = _build_folder(tmp_path, "b", "X")
    commands = json.loads(build.compile_commands.read_text())
    commands[0]["arguments"][1:1] = ["-freflection", "-fno-such-thing=2", "-Wno-such-warning", "-Wsurely-not-one", "-Wall"]
    build.compile_commands.write_text(json.dumps(commands))
    core.workspace.set_active_build(build)
    core.documents.open("a.cpp", text)
    found = _wait(lambda: core.facts.of("a.cpp", "diagnostic"))
    assert [fact.message for fact in found] == ["Use of undeclared identifier 'undefined_name'"]


@needs_clangd
@pytest.mark.timeout(90)
def test_a_header_is_read_with_the_command_of_a_file_that_includes_it(tmp_path):
    """By itself clangd borrows the command of the file whose name is nearest: another target's here."""
    (tmp_path / "part.hpp").write_text("#ifndef FROM_THE_BUILD\n#error no such define\n#endif\nint part();\n")
    (tmp_path / "part_tool.cpp").write_text("int tool;\n")
    (tmp_path / "zz.cpp").write_text('#include "part.hpp"\nint part() { return FROM_THE_BUILD; }\n')
    commands = [{"directory": str(tmp_path), "file": name, "arguments": ["c++", *flags, "-c", name]} for name, flags in (("part_tool.cpp", []), ("zz.cpp", ["-DFROM_THE_BUILD=1"]))]
    (tmp_path / "compile_commands.json").write_text(json.dumps(commands))
    core = _core(tmp_path)
    stop_map, stop = module_map.activate(core), activate(core)
    core.settled.set()
    try:
        core.documents.open("part.hpp")
        assert _wait(lambda: core.facts.of("part.hpp", "symbol") or core.module_map._scanned.is_set())
        _wait(lambda: False, 4)
        _wait(lambda: core.facts.of("part.hpp", "diagnostic") == [], 20)
        assert core.facts.of("part.hpp", "diagnostic") == []
        core.documents.close("part.hpp")
        core.documents.open("part.hpp")  # told already
        _wait(lambda: False, 3)
        assert core.facts.of("part.hpp", "diagnostic") == []
    finally:
        stop()
        stop_map()


LAYOUT = """#include <cstdint>
struct Base { virtual ~Base(); };
struct Sample {
    char kind;
    double value;
    std::uint8_t flags;
    static int count;
    struct Inner { int a; } inner;
};
struct Child : Base { int id; };
template <class T> struct Box { T value; };
"""


@needs_clangd
@pytest.mark.timeout(60)
def test_how_a_structure_lies_in_memory(core, tmp_path):
    (tmp_path / "a.cpp").write_text(LAYOUT)
    core.documents.open("a.cpp")
    assert _wait(lambda: core.commands.run("cpp.structure_layout", path="a.cpp", line=5).startswith("Sample"))
    said = {line: core.commands.run("cpp.structure_layout", path="a.cpp", line=line) for line in (5, 8, 10, 11, 1)}
    assert said[5].split("\n") == [
        "Sample: 24 bytes, aligned on 8, 10 bytes unused; 16 bytes with the most aligned fields first",
        "  kind: at 0: 1 byte, then 7 bytes unused", "  value: at 8: 8 bytes", "  flags: at 16: 1 byte, then 3 bytes unused", "  inner: at 20: 4 bytes",
    ]
    assert said[8].startswith("Inner: 4 bytes") and said[10] == "Child: 16 bytes, aligned on 8, 4 bytes unused\n  id: at 8: 4 bytes, then 4 bytes unused"
    assert "template" in said[11] and "Put the caret" in said[1]


@pytest.mark.parametrize(
    ("name", "foreign"),
    [
        ("arm-none-eabi-g++", True), ("sparc-rtems-gcc", True), ("aarch64-linux-gnu-gcc-14", True), ("x86_64-w64-mingw32-g++", True),
        ("x86_64-redhat-linux-gcc", False), ("gcc-14", False), ("c++", False), ("clang++-22", False), ("my-tool", False),
    ],
)  # fmt: skip
def test_a_compiler_for_another_machine_says_so_by_its_name(name, foreign):
    assert _is_foreign(name, "x86_64-linux") == foreign


@pytest.mark.skipif(os.name != "posix", reason="the compiler is a script")
def test_clangd_may_ask_the_cross_compiler_of_a_trusted_folder(core, tmp_path):
    compiler = tmp_path.parent / f"{tmp_path.name}-tools" / "sparc-rtems-gcc"
    compiler.parent.mkdir()
    compiler.write_text("#!/bin/sh\n")
    compiler.chmod(0o755)
    folder = tmp_path / "b"
    (folder / "meson-info").mkdir(parents=True)
    said = {"host": {"c": {"exelist": ["ccache", str(compiler)]}, "cpp": {"exelist": ["c++"]}}}
    (folder / "meson-info" / "intro-compilers.json").write_text(json.dumps(said))
    (folder / "compile_commands.json").write_text("[]")
    build = BuildFolder(folder, "b", folder / "compile_commands.json", ())
    core.workspace.set_active_build(build)
    assert _arguments(core, build) == [f"--compile-commands-dir={folder}"]
    Trust().trust(tmp_path)
    assert _arguments(core, build) == [f"--compile-commands-dir={folder}", f"--query-driver={compiler}"]


@pytest.mark.skipif(os.name != "posix", reason="the compiler is a script")
def test_a_compiler_named_after_cmake_s_project_line_is_known_by_the_commands(core, tmp_path, monkeypatch):
    """`project(p)` then `set(CMAKE_C_COMPILER arm-none-eabi-gcc)`: the cache still says this computer's."""
    tools = tmp_path.parent / f"{tmp_path.name}-tools"
    tools.mkdir()
    for name in ("arm-none-eabi-gcc", "arm-none-eabi-g++"):
        (tools / name).write_text("#!/bin/sh\n")
        (tools / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    folder = tmp_path / "b"
    folder.mkdir()
    (folder / "CMakeCache.txt").write_text("CMAKE_C_COMPILER:FILEPATH=/usr/bin/cc\n")
    commands = ["arm-none-eabi-gcc -c a.c", "/usr/bin/ccache arm-none-eabi-g++ -DN=1 -c b.cpp", "/usr/bin/c++ -c c.cpp"]
    (folder / "compile_commands.json").write_text(json.dumps([{"directory": str(folder), "command": each, "file": each.split()[-1]} for each in commands], indent=2))
    build = BuildFolder(folder, "b", folder / "compile_commands.json", ())
    core.workspace.set_active_build(build)
    Trust().trust(tmp_path)
    assert _arguments(core, build)[1:] == [f"--query-driver={tools / 'arm-none-eabi-g++'},{tools / 'arm-none-eabi-gcc'}"]


@pytest.mark.skipif(os.name != "posix", reason="the compiler is a script")
def test_a_project_for_an_espressif_chip_has_the_clangd_of_esp_idf(core, tmp_path, monkeypatch):
    from candide.plugins.lsp_language import LspLanguage, Spec

    monkeypatch.setattr(LspLanguage, "_told_now", lambda self: (["/usr/bin/clangd", "--log=error"], {}))
    monkeypatch.setattr("candide.plugins.esp_idf.find", lambda: None)
    monkeypatch.setattr(LspLanguage, "__init__", lambda self, core, spec: setattr(self, "_core", core))
    language = CppLanguage(core, Spec("cpp"))
    for compiler, brought, program in (
        ("/t/riscv32-esp-elf-gcc", "/t/esp/clangd", "/t/esp/clangd"), ("/t/riscv32-esp-elf-gcc", None, "/usr/bin/clangd"), ("/t/arm-gcc", "/t/esp/clangd", "/usr/bin/clangd"),
    ):
        monkeypatch.setattr("candide.plugins.cpp_lang._compilers", lambda _core: [compiler])
        monkeypatch.setattr("candide.plugins.esp_idf.clangd", lambda _install: brought)
        assert language._told_now() == ([program, "--log=error"], {})


def test_a_header_that_brings_others_is_a_hint_unless_the_project_asks(core, tmp_path, monkeypatch):
    from candide.core.location import Position, Range
    from candide.lsp.session import Diagnostic
    from candide.plugins.lsp_language import LspLanguage, Spec

    seen = []
    monkeypatch.setattr(LspLanguage, "__init__", lambda self, core, spec: setattr(self, "_core", core))
    monkeypatch.setattr(LspLanguage, "_publish_diagnostics", lambda self, path, version, items: seen.append([item.severity for item in items]))
    at = Range(Position(0, 0), Position(0, 1))
    items = [Diagnostic(at, "warning", "m", code) for code in ("unused-includes", "-Wunused", "drv_unknown_argument")]
    language = CppLanguage(core, Spec("cpp"))
    language._publish_diagnostics("a.c", 1, items)
    (tmp_path / ".clangd").write_text("Diagnostics:\n  UnusedIncludes: Strict\n")
    language._publish_diagnostics("a.c", 2, items)
    assert seen == [["hint", "warning"], ["warning", "warning"]]


def test_without_a_build_a_header_not_found_hides_the_errors_that_come_of_it(core, tmp_path, monkeypatch):
    from candide.lsp.session import Diagnostic
    from candide.plugins.lsp_language import LspLanguage

    language = core.code_model.provider_of("cpp")
    seen = []
    monkeypatch.setattr(LspLanguage, "_publish_diagnostics", lambda _self, _path, _version, items: seen.append([item.message for item in items]))
    place = Range(Position(0, 0), Position(0, 1))
    follows, unused = Diagnostic(place, "error", "Unknown type name 'gchar'", "unknown_typename"), Diagnostic(place, "warning", "Unused variable 'a'", "-Wunused")
    lacks = Diagnostic(place, "error", "'config.h' file not found", "pp_file_not_found")
    language._publish_diagnostics("a.c", 1, [lacks, follows, unused])
    language._publish_diagnostics("a.c", 1, [follows, unused])
    (tmp_path / "compile_commands.json").write_text("[]")
    language._publish_diagnostics("a.c", 1, [lacks, follows])
    assert seen == [[lacks.message], [follows.message, unused.message], [lacks.message, follows.message]]


@needs_clangd
@pytest.mark.timeout(60)
def test_the_project_is_read_when_the_first_file_opened_is_a_header(tmp_path):
    """A header's command is told to clangd, which then did not look for the others."""
    (tmp_path / "part.hpp").write_text("int part();\n")
    (tmp_path / "part.cpp").write_text('#include "part.hpp"\nint part() { return 1; }\n')
    (tmp_path / "other.cpp").write_text("int far_away() { return 2; }\n")
    commands = [{"directory": str(tmp_path), "file": name, "arguments": ["c++", "-c", name]} for name in ("part.cpp", "other.cpp")]
    (tmp_path / "compile_commands.json").write_text(json.dumps(commands))
    core = _core(tmp_path)
    stop_map, stop = module_map.activate(core), activate(core)
    try:
        core.documents.open("part.hpp", lease=True)
        assert _wait(lambda: core.module_map._scanned.is_set())
        core.settled.set()  # the server starts when the header's command is known
        found = lambda: [each.location.path for each in core.code_model.workspace_symbols_async("far_away").result(10)]  # noqa: E731
        assert _wait(lambda: found() == ["other.cpp"], 20)
    finally:
        stop()
        stop_map()


@needs_clangd
@pytest.mark.timeout(60)
def test_a_note_is_under_its_error_and_no_problem_of_its_own(core, tmp_path):
    (tmp_path / "a.cpp").write_text("int litres_needed();\nint main() { return litresneeded(); }\n")
    core.documents.open("a.cpp")
    (error,) = _wait(lambda: core.facts.of("a.cpp", "diagnostic"))
    assert "declared here" not in error.message and error.data["notes"] == ["a.cpp:1:5: note: 'litres_needed' declared here"]


@pytest.fixture
def mapped(tmp_path):
    """With the map of includes, as in a window."""
    core = _core(tmp_path)
    stop_map, stop = module_map.activate(core), activate(core)
    core.settled.set()
    yield core
    stop()
    stop_map()


def _built_by_a_script(root, flags):
    """A firmware that no build system of the project knows, as LiteX leaves it."""
    build = root / "fw" / "build"
    build.mkdir(parents=True)
    (root / "fw" / "main.c").write_text("int twice(int a);\nint main(void) { return twice(3); }\nint other(void) { return nope; }\n")
    (root / "fw" / "twice.c").write_text("int twice(int a) { return 2 * a; }\n")
    (build / "compile_commands.json").write_text(json.dumps([
        {"directory": str(root / "fw"), "file": name, "command": f"riscv64-unknown-elf-gcc {flags} -ffreestanding -c {name}"} for name in ("main.c", "twice.c")
    ]))


@needs_clangd
def test_a_firmware_whose_script_names_its_processor_as_gcc_does_is_read(mapped, tmp_path):
    core = mapped
    _built_by_a_script(tmp_path, "-march=rv32i2p0_mac -mabi=ilp32")
    core.documents.open("fw/main.c")
    said = lambda: [fact.message for fact in core.facts.of("fw/main.c", "diagnostic")]
    assert _wait(lambda: any("nope" in each for each in said())), said()
    at = Position(1, 27)
    place = Location("fw/main.c", Range(at, at))
    found = lambda: [each.path for each in core.code_model.definition_async(place).result(10)]
    assert _wait(lambda: found() == ["fw/twice.c"]), found()


@needs_clangd
def test_a_file_that_clangd_cannot_read_says_so(mapped, tmp_path):
    core = mapped
    _built_by_a_script(tmp_path, "-march=rv32im -mabi=nonsense")
    core.documents.open("fw/main.c")
    core.code_model.definition_async(Location("fw/main.c", Range(Position(1, 27), Position(1, 27)))).result(10)
    said = lambda: [(fact.data["code"], fact.message) for fact in core.facts.of("fw/main.c", "diagnostic")]
    ask = lambda: core.code_model.definition_async(Location("fw/main.c", Range(Position(1, 27), Position(1, 27)))).result(10)
    assert _wait(lambda: ask() or any(code == "unread" and "-mabi" in message for code, message in said())), said()


def test_a_file_that_was_not_read_is_said_beside_the_headers_it_lacks():
    said = [types.SimpleNamespace(code=code, message=message) for code, message in (("pp_file_not_found", "'a.h' file not found"), ("unread", "no"), ("other", "follows"))]
    assert [each.code for each in _without_what_follows(said)] == ["pp_file_not_found", "unread"]
