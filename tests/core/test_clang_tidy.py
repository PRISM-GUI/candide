"""What clang-tidy is given, and what is kept of its words; then the driver, with a program in its place."""

import json
import os
import sys

from candide.core import clang_tidy, tidy_fixes
from candide.core.build_progress import how_far
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range


def test_a_project_that_says_what_to_look_for_is_heard():
    assert clang_tidy.arguments("tidy", has_settings=True) == ["tidy", "--quiet", "--header-filter=.*"]
    [*_others, checks] = clang_tidy.arguments("tidy", has_settings=False)
    assert checks.startswith("--checks=-*,clang-analyzer-*,bugprone-*") and "-bugprone-easily-swappable-parameters" in checks


def test_the_commands_write_no_file_and_have_no_launcher():
    entry = {"directory": "/b", "file": "../a b.cpp", "command": "ccache g++ -I../inc -std=c++20 -MD -MF a.d -o a.o -c \"../a b.cpp\""}
    [told] = clang_tidy.commands_of({"a b.cpp": entry, "other.cpp": {}}, ["a b.cpp"])
    assert (told["directory"], told["file"], told["arguments"][0]) == ("/b", "../a b.cpp", "g++")
    assert "../a b.cpp" in told["arguments"] and not {"-MD", "-MF", "a.d", "-o", "a.o", "ccache"} & set(told["arguments"])


def test_several_files_at_once_each_named_from_where_it_is_compiled(tmp_path, capsys):
    fake = tmp_path / "tidy.py"
    fake.write_text(
        "import sys\n"
        "if sys.argv[-1].endswith('broken.cpp'): print('cannot start', file=sys.stderr); sys.exit(1)\n"
        "print('../src/a.h:3:4: warning: wrong [bugprone-x]\\n  int x;\\n/abs/b.h:1:1: note: here')\n"
        "print('12 warnings generated.\\nSuppressed 11 warnings (11 in non-user code).')\n"
    )
    entries = [{"directory": str(tmp_path), "file": name, "arguments": ["c++"]} for name in ("a.cpp", "broken.cpp")]
    (tmp_path / clang_tidy.COMMANDS).write_text(json.dumps(entries))
    clang_tidy.run_all(str(tmp_path), 2, [sys.executable, str(fake)])
    lines = capsys.readouterr().out.splitlines()
    assert how_far(lines).text == "2 of 2"
    about = f"{os.path.normpath(str(tmp_path.parent / 'src/a.h'))}:3:4: warning: wrong [bugprone-x]"
    assert about in lines and "  int x;" in lines and "/abs/b.h:1:1: note: here" in lines and f"{tmp_path / 'broken.cpp'}: cannot start" in lines
    assert not [line for line in lines if "generated" in line or "Suppressed" in line]


def test_a_template_is_told_once_for_all_its_types():
    at = lambda line: Location("a.h", Range(Position(line, 0), Position(line, 0)))  # noqa: E731
    said = [(1, "'v' of type 'A' is copied [performance-x]"), (1, "'v' of type 'B' is copied [performance-x]"), (1, "other [bugprone-y]"), (2, "'v' of type 'A' is copied [performance-x]")]
    kept = clang_tidy.once(Fact("diagnostic", at(line), "build.check", None, message) for line, message in said)
    assert [fact.message for fact in kept] == [said[0][1], said[2][1], said[3][1]]


def test_what_clang_cannot_read_is_told_apart():
    assert clang_tidy.not_read("/a.cpp:1:1: error: expected expression [clang-diagnostic-error]")
    assert clang_tidy.not_read("/a.cpp:1:1: error: cannot be narrowed [clang-diagnostic-c++11-narrowing]")
    assert not clang_tidy.not_read("/a.cpp:1:1: warning: unused [clang-diagnostic-unused-variable]")
    assert not clang_tidy.not_read("error: unknown argument: '-freflection' [clang-diagnostic-error]")
    assert not clang_tidy.not_read("/a.cpp:1:1: error: x [bugprone-x,-warnings-as-errors]")


def test_the_files_clang_cannot_read_are_told_apart_on_windows_too():
    said = ("error: expected expression [clang-diagnostic-error]", "warning: unused [clang-diagnostic-unused-variable]")
    lines = [f"{path}:{line}:1: {what}" for path in (r"C:\p\a.cpp", r"C:\p\b.cpp", "/p/a.cpp") for line in (1, 2) for what in said]
    assert clang_tidy.files_not_read(lines) == {r"C:\p\a.cpp", r"C:\p\b.cpp", "/p/a.cpp"}


EXPORTED = """\
---
MainSourceFile:  '{folder}/src/a.cpp'
Diagnostics:
  - DiagnosticName:  bugprone-x
    DiagnosticMessage:
      Message:         say what is wrong [bugprone-x]
      FilePath:        './src/a.cpp'
      FileOffset:      4
      Replacements:
        - FilePath:        './src/a.cpp'
          Offset:          4
          Length:          1
          ReplacementText: "b"
    Level:           Warning
    BuildDirectory:  '{folder}'
"""


def _tidy_in_its_place(tmp_path, exported: str | None = None) -> list[str]:
    """A clang-tidy of its own, which exports a file of its own: one fix of `src/a.cpp`, or `exported`."""
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "src" / "a.cpp").write_text("int a;\n", encoding="utf-8")
    fake = tmp_path / "tidy.py"
    fake.write_text(
        "import pathlib, sys\n"
        'export = next(word.split("=", 1)[1] for word in sys.argv if word.startswith("--export-fixes="))\n'
        f"pathlib.Path(export).write_text({(exported if exported is not None else EXPORTED.format(folder=tmp_path))!r})\n"
        "print('src/a.cpp:1:5: warning: wrong [bugprone-x]')\n"
    )
    (tmp_path / clang_tidy.COMMANDS).write_text(json.dumps([{"directory": str(tmp_path), "file": "src/a.cpp", "arguments": ["c++"]}]))
    return [sys.executable, str(fake)]


def test_what_it_would_change_is_kept_beside_the_files_it_read(tmp_path, capsys):
    clang_tidy.run_all(str(tmp_path), 1, _tidy_in_its_place(tmp_path))
    assert f"{tmp_path / 'src' / 'a.cpp'}:1:5: warning: wrong [bugprone-x]" in capsys.readouterr().out
    source = str(tmp_path / "src" / "a.cpp")
    [data] = json.loads((tmp_path / clang_tidy.FIXES).read_text(encoding="utf-8"))
    assert tidy_fixes.fix_of(data) == tidy_fixes.Fix("bugprone-x", source, 0, 4, (tidy_fixes.Hunk(source, "int a;", ((4, 5, "b"),), 0, 1, None, "", True),))
    assert [name for name in os.listdir(tmp_path) if name.startswith("fixes-")] == []


def test_an_export_that_cannot_be_read_keeps_what_it_said(tmp_path, capsys):
    clang_tidy.run_all(str(tmp_path), 1, _tidy_in_its_place(tmp_path, exported="Diagnostics: ["))
    assert f"{tmp_path / 'src' / 'a.cpp'}:1:5: warning: wrong [bugprone-x]" in capsys.readouterr().out
    assert json.loads((tmp_path / clang_tidy.FIXES).read_text(encoding="utf-8")) == []


def test_a_header_that_two_files_include_is_one_fix():
    hunks = (tidy_fixes.Hunk("/p/a.h", "int a;", ((0, 3, "long"),), 0, 1, None, None, True),)
    same = tidy_fixes.Fix("bugprone-x", "/p/a.h", 3, 4, hunks)
    other = tidy_fixes.Fix("bugprone-y", "/p/a.h", 3, 4, hunks)
    assert clang_tidy.each_once([same, same, other]) == [same, other]
