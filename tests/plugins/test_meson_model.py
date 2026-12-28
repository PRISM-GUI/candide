import dataclasses
import json
import os
import pathlib
import shutil

from candide.core.runner import LocalRunner
from candide.plugins.build_model import Compiler, Library, Option, Target, Test, TestResult, importable_from, option_text, python_paths, runs_pytest
from candide.plugins.meson_model import declared_line, files_of_tests, read_model

FIXTURE = pathlib.Path(__file__).parent.parent / "fixtures" / "meson_project" / "builddir"


def _model(folder):
    return read_model(folder, LocalRunner().read_text)


def test_targets_and_tests_come_from_the_introspection_files():
    model = _model(FIXTURE)
    assert model.folder == FIXTURE
    assert model.targets[0] == Target("app", "executable", "app@exe", ("app",), declared="meson.build")
    assert [target.name for target in model.targets] == ["app", "_ext"]
    assert model.tests == (Test("basic", ("meson_project:basic",), command=("app",), folder="builddir"),)


def test_where_a_target_is_made_and_from_what(tmp_path):
    said = {
        "intro-targets.json": [{
            "name": "fmt", "id": "f@sta", "type": "static library", "filename": ["/p/b/libfmt.a"], "defined_in": "/p/subprojects/fmt/meson.build",
            "subproject": "fmt", "target_sources": [{"language": "cpp", "sources": ["/p/a.cc", "/p/b.cc"]}, {"linker": ["ld"]}, {"sources": ["/p/a.cc"]}],
        }],
        "intro-compilers.json": {"host": {"cpp": {"id": "gcc", "version": "16.2.1"}, "rust": {"id": "rustc"}}, "build": {"c": {"id": "clang"}}},
        "intro-dependencies.json": [
            {"name": "zlib", "version": "1.3", "type": "pkgconfig"}, {"name": "threads", "version": "unknown", "type": "system"},
            {"name": "zlib", "version": "1.3", "type": "pkgconfig"}, {"version": "2"}, None,
        ],
    }
    (tmp_path / "meson-info").mkdir()
    for name, what in said.items():
        (tmp_path / "meson-info" / name).write_text(json.dumps(what))
    model = _model(tmp_path)
    (target,) = model.targets
    assert (target.declared, target.line, target.part) == ("/p/subprojects/fmt/meson.build", None, "fmt")
    assert target.sources == ("/p/a.cc", "/p/b.cc")
    assert model.compilers == (Compiler("C++", "gcc", "16.2.1"), Compiler("Rust", "rustc", ""))
    assert model.libraries == (Library("threads", "", "system"), Library("zlib", "1.3", "pkgconfig"))


def test_the_line_that_makes_a_target():
    text = "project('app')\n\nlib = static_library('app',\n  'a.c')\nexecutable(\n  \"tool.x\", 'b.c')\npy.extension_module('_ext')\nexecutable(name)\n"
    assert [declared_line(text, name) for name in ("app", "tool.x", "_ext", "toolax", "name")] == [2, 4, 6, None, None]


def test_machine_files_come_from_the_setup_record():
    model = _model(FIXTURE)
    assert model.cross_files == ("/x/arm.ini",)
    assert model.native_files == ("/x/gcc.ini", "/x/ccache.ini")


def test_results_come_from_the_test_log():
    assert _model(FIXTURE).results == (
        TestResult("basic", "OK", 0.5),
        TestResult("other", "FAIL", 1.25),
    )


def test_options_come_from_the_introspection_file(tmp_path):
    folder = tmp_path / "b"
    shutil.copytree(FIXTURE, folder)
    options = [
        {"name": "b_lto", "value": False, "section": "base", "machine": "any",
         "type": "boolean", "description": "Use -flto"},
        {"name": "buildtype", "value": "debug", "section": "core", "machine": "any",
         "type": "combo", "description": "Build type",
         "choices": ["plain", "debug", "debugoptimized", "release", "minsize", "custom"]},
        {"name": "backend_max_links", "value": 0, "section": "backend", "machine": "any",
         "type": "integer", "description": "Maximum number of link processes to run in parallel."},
        {"name": "prefix", "value": "/usr/local", "section": "directory", "machine": "any",
         "type": "string", "description": "Preferred installation prefix."},
        {"name": "cpp_args", "value": ["-O1", "-g"], "section": "compiler", "machine": "any",
         "type": "array", "description": "Extra arguments passed to the C++ compiler."},
        {"name": "docs", "value": "auto", "section": "user", "machine": "any",
         "type": "feature", "description": "Build the documentation.",
         "choices": ["enabled", "disabled", "auto"]},
        {"name": "b_lto", "value": False, "section": "base", "machine": "build",
         "type": "boolean", "description": "Use -flto"},
        {"value": 1},
    ]
    (folder / "meson-info" / "intro-buildoptions.json").write_text(json.dumps(options), encoding="utf-8")
    assert _model(folder).options == (
        Option("b_lto", "base", "boolean", False, (), "Use -flto"),
        Option("buildtype", "core", "combo", "debug",
               ("plain", "debug", "debugoptimized", "release", "minsize", "custom"), "Build type"),
        Option("backend_max_links", "backend", "integer", 0, (),
               "Maximum number of link processes to run in parallel."),
        Option("prefix", "directory", "string", "/usr/local", (), "Preferred installation prefix."),
        Option("cpp_args", "compiler", "array", ("-O1", "-g"), (),
               "Extra arguments passed to the C++ compiler."),
        Option("docs", "user", "feature", "auto", ("enabled", "disabled", "auto"),
               "Build the documentation."),
    )


def test_option_text_is_what_meson_configure_takes():
    assert option_text(Option("b_lto", "base", "boolean", True)) == "true"
    assert option_text(Option("b_lto", "base", "boolean", False)) == "false"
    assert option_text(Option("cpp_args", "compiler", "array", ("-O1", "-g"))) == "-O1,-g"
    assert option_text(Option("backend_max_links", "backend", "integer", 0)) == "0"
    assert option_text(Option("buildtype", "core", "combo", "debug")) == "debug"


def test_an_unfinished_folder_gives_an_empty_model(tmp_path):
    empty = _model(tmp_path)
    assert (empty.targets, empty.tests, empty.native_files, empty.results, empty.options) == (
        (), (), (), (), (),
    )

    partial = tmp_path / "partial"
    shutil.copytree(FIXTURE, partial)
    (partial / "meson-info" / "intro-targets.json").write_text('[{"name": "a"', encoding="utf-8")
    (partial / "meson-info" / "intro-buildoptions.json").write_text('[{"name": "a"', encoding="utf-8")
    (partial / "meson-private" / "cmd_line.txt").write_text("[properties]\nnative_file = ['/x", encoding="utf-8")
    (partial / "meson-logs" / "testlog.json").write_text("{broken\n", encoding="utf-8")
    model = _model(partial)
    assert model.targets == ()
    assert model.options == ()
    assert model.native_files == ()
    assert model.results == ()
    assert model.tests  # the readable files still count


def test_python_paths_are_the_folders_of_extension_modules(monkeypatch):
    monkeypatch.setattr("candide.plugins.build_model._EXTENSION_SUFFIXES", (".so",))  # the fixture is a Linux build
    assert python_paths(_model(FIXTURE)) == [FIXTURE / "python"]


def test_a_package_the_build_puts_together_is_imported_from_above_it(tmp_path):
    (tmp_path / "demo" / "inner").mkdir(parents=True)
    assert importable_from([tmp_path / "demo"]) == [tmp_path / "demo"]
    for folder in ("demo", "demo/inner"):
        (tmp_path / folder / "__init__.py").touch()
    assert importable_from([tmp_path / "demo" / "inner", tmp_path / "demo", tmp_path]) == [tmp_path]


def test_whether_the_build_runs_pytest_itself():
    model = dataclasses.replace(_model(FIXTURE), tests=(Test("a", command=("/usr/bin/python3", "tests/test_a.py")),))
    assert not runs_pytest(model)
    assert runs_pytest(dataclasses.replace(model, tests=(*model.tests, Test("b", command=("python3", "-m", "pytest", "tests")))))
    assert runs_pytest(dataclasses.replace(model, tests=(Test("b", command=("/usr/bin/pytest", "tests")),)))


def test_python_paths_hold_what_the_tests_import_from(tmp_path):
    here, there = str(tmp_path / "python"), str(tmp_path / "build")
    tests = tuple(Test(str(at), environment=(("OTHER", "/x"), ("PYTHONPATH", said))) for at, said in enumerate((os.pathsep.join([here, there, "$PYTHONPATH", ""]), here)))
    model = dataclasses.replace(_model(FIXTURE), targets=(), tests=tests)
    assert python_paths(model) == [tmp_path / "python", tmp_path / "build"]


def test_deeply_nested_introspection_and_test_log_give_nothing(tmp_path):
    folder = tmp_path / "b"
    shutil.copytree(FIXTURE, folder)
    (folder / "meson-info" / "intro-targets.json").write_text("[" * 500_000, encoding="utf-8")
    (folder / "meson-logs" / "testlog.json").write_text("[" * 500_000 + "\n", encoding="utf-8")

    model = _model(folder)

    assert model.targets == ()
    assert model.results == ()


def test_how_a_test_is_run(tmp_path):
    folder = tmp_path / "builddir"
    (folder / "meson-info").mkdir(parents=True)
    said = [{"name": "quick", "suite": ["p"], "cmd": [f"{folder}/hello", "--fast"], "workdir": None, "env": {"MODE": "x"}}, {"name": "old"}]
    (folder / "meson-info" / "intro-tests.json").write_text(json.dumps(said))
    quick, old = read_model(folder, lambda path: path.read_text() if path.is_file() else None).tests
    assert (quick.command, quick.folder, quick.environment) == ((f"{folder}/hello", "--fast"), "", (("MODE", "x"),)) and old.command == ()


def test_the_runs_of_a_repeated_test_are_one_result_the_failed_one(tmp_path):
    (tmp_path / "meson-logs").mkdir()
    runs = [("OK", 1.0), ("FAIL", 2.0), ("INTERRUPT", 3.0), ("INTERRUPT", 4.0)]
    lines = [json.dumps({"name": "p:now and then", "result": result, "duration": seconds}) for result, seconds in runs]
    (tmp_path / "meson-logs" / "testlog.json").write_text("\n".join(lines))
    assert _model(tmp_path).results == (TestResult("now and then", "FAIL", 2.0, runs=2),)


def test_the_files_of_a_test_named_from_the_folder_are_kept(tmp_path):
    folder = tmp_path / "builddir"
    (folder / "meson-info").mkdir(parents=True)
    targets = [{"name": "app", "id": "app@exe", "type": "executable", "filename": ["app"]}]
    (folder / "meson-info" / "intro-targets.json").write_text(json.dumps(targets))
    (folder / "meson-info" / "intro-tests.json").write_text(json.dumps([{"name": "basic", "depends": ["app@exe"]}]))

    assert files_of_tests(folder, ["basic"], LocalRunner().read_text) == ["app"]
