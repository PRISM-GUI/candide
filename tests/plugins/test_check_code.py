"""Build > Check the Code for Meson and CMake: the real clang-tidy, over files that GCC compiles."""

import shutil

import pytest
from tests_helpers_toolchain import reads_cpp

from candide.core import clang_tidy
from candide.core.core import open_workspace
from candide.core.trust import Trust

pytestmark = [
    pytest.mark.skipif(not all(map(shutil.which, ("meson", "ninja", "c++", "clang-tidy"))), reason="needs meson, ninja and clang-tidy"),
    pytest.mark.skipif(shutil.which("clang++") is not None and not reads_cpp("clang++"), reason="clang cannot read this machine's C++ library"),
]
MESON = "project('p', 'cpp')\nexecutable('one', 'src/one.cpp', 'src/two.cpp', cpp_args: cpp_args)\n"
WRONG_LOOP = "    for (std::string word : words) all += word.size();\n"
HELPER = "#pragma once\n#include <string>\n#include <vector>\ninline int half(int a, int b) { return (a < b) && (a < b) ? a : b; }\n"
ONE = '#include "helper.h"\nint count(const std::vector<std::string>& words) {\n    int all = 0;\n' + WRONG_LOOP + "    return all;\n}\nint main() { return count({}); }\n"
TWO = "int zero(int by) { int none = 0; return by / none; }\n"


@pytest.fixture
def core(tmp_path):
    root = tmp_path / "p"
    (root / "src").mkdir(parents=True)
    # -fconserve-stack: clang does not know it
    (root / "meson.build").write_text(MESON.replace("cpp_args: cpp_args", "cpp_args: meson.get_compiler('cpp').get_id() == 'gcc' ? ['-fconserve-stack'] : []"))
    for name, text in (("helper.h", HELPER), ("one.cpp", ONE), ("two.cpp", TWO)):
        (root / "src" / name).write_text(text)
    Trust().trust(root)
    core = open_workspace(root)
    assert core.commands.run("meson.setup", name="build").exit_code == 0
    yield core
    core.close()


def _said(core):
    return sorted((fact.location.path, fact.location.range.start.line + 1, fact.message.rpartition("[")[2]) for fact in core.facts.all("diagnostic") if fact.source == "build.check")


LOOP, HALF = ("src/one.cpp", 4, "performance-for-range-copy]"), ("src/helper.h", 4, "misc-redundant-expression]")
DIVISION = ("src/two.cpp", 1, "clang-analyzer-core.DivideZero]")


def test_the_whole_project_then_only_some_files(core):
    root, check = core.workspace.root, lambda **given: core.commands.run("meson.check", **given)
    result = check()
    assert (result.exit_code, result.errors, result.warnings, result.note) == (0, 0, 2, "")
    assert _said(core) == [LOOP, DIVISION]
    (root / "src/one.cpp").write_text(ONE.replace("std::string word :", "const std::string& word :"))
    (root / "src/two.cpp").write_text("int zero(int by) { return by; }\n")
    assert check(files=["src/one.cpp"]).warnings == 0
    assert _said(core) == [DIVISION]  # what was said of the others stays until they are read again
    assert check().warnings == 0 and _said(core) == []


def test_the_project_says_what_to_look_for_and_a_header_is_read_through_what_includes_it(core):
    (core.workspace.root / clang_tidy.SETTINGS).write_text("Checks: '-*,misc-redundant-expression'\nWarningsAsErrors: '*'\n")
    core.module_map.uses()
    result = core.commands.run("meson.check", files=["src/helper.h"])
    assert (result.errors, _said(core)) == (1, [("src/helper.h", 4, "misc-redundant-expression,-warnings-as-errors]")])
    assert "Checks" in (core.workspace.root / clang_tidy.SETTINGS).read_text()


def test_what_only_gcc_reads_is_counted_and_not_shown(core):
    (core.workspace.root / "src/two.cpp").write_text("int f() { return __builtin_no_such_thing(); }\n")
    result = core.commands.run("meson.check")
    assert _said(core) == [LOOP] and result.note == "clang cannot read all of 1 file, which is for another compiler"


def test_what_cannot_be_checked_says_why(core, monkeypatch):
    with pytest.raises(ValueError, match="compiles none of these files"):
        core.commands.run("meson.check", files=["src/none.cpp"])
    monkeypatch.setattr(clang_tidy, "program", lambda _root: None)
    with pytest.raises(ValueError, match="File > Set Up Tools"):
        core.commands.run("meson.check")
    Trust().distrust(core.workspace.root)
    with pytest.raises(ValueError, match="trust this folder"):
        core.commands.run("meson.check")


def test_what_it_proposes_is_made_and_still_compiles(core):
    root = core.workspace.root
    (root / clang_tidy.SETTINGS).write_text("Checks: '-*,modernize-use-nullptr,modernize-use-override,modernize-use-equals-default,performance-for-range-copy'\nHeaderFilterRegex: '.*'\n")
    (root / "src/helper.h").write_text(HELPER + "// \u00e9\nstruct Base { virtual ~Base() {} };\nstruct Two : Base { virtual ~Two() {} };\ninline bool same(int* a, int* b) { return a == b; }\ninline bool none() { return same(0, 0); }\n")
    (root / "src/two.cpp").write_text('#include "helper.h"\nint zero(int by) { return none() ? by : 0; }\n')
    assert core.commands.run("meson.check").warnings == 6
    fix = lambda **given: core.commands.run("cpp.fix_check", **given)
    assert fix(path="src/helper.h", line=9, check="modernize-use-nullptr", all_like_it=True) == "Fixed 2 places in 1 file"
    assert fix(path="src/helper.h", line=7) == "Fixed 2 places in 1 file"  # "override" and "= default", on one line
    assert fix(path="src/one.cpp", line=4) == "Fixed 1 place in 1 file"
    text = (root / "src/helper.h").read_text()
    assert "struct Two : Base { ~Two() override = default; };" in text and "same(nullptr, nullptr)" in text
    assert "for (const std::string& word : words)" in (root / "src/one.cpp").read_text()
    assert core.commands.run("meson.build").exit_code == 0
    assert core.commands.run("meson.check").warnings == 1 and _said(core) == [("src/helper.h", 6, "modernize-use-equals-default]")]
