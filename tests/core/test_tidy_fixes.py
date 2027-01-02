"""The changes clang-tidy says it would make, read from the YAML it exports, and made on a text as it is now."""

import json
import pathlib
import time

from candide.core import tidy_fixes

EXPORT = """\
---
MainSourceFile:  '/tmp/p/a.cpp'
Diagnostics:
  - DiagnosticName:  performance-unnecessary-value-param
    DiagnosticMessage:
      Message:         'the parameter ''s'' of type ''std::string'' (aka ''basic_string<char>'') is copied for each invocation …'
      FilePath:        './a.h'
      FileOffset:      62
      Replacements:
        - FilePath:        './a.h'
          Offset:          50
          Length:          0
          ReplacementText: 'const '
        - FilePath:        './a.h'
          Offset:          61
          Length:          0
          ReplacementText: '&'
    Level:           Warning
    BuildDirectory:  '/tmp/p'
  - DiagnosticName:  bugprone-narrowing-conversions
    DiagnosticMessage:
      Message:         …
      FilePath:        './a.h'
      FileOffset:      74
      Replacements:    []
"""

# 13 bytes, then 18: the third line begins at 50 - 19.
HEADER = "// ab ééé\n#include <string>\nvoid Champion::set(std::string s) {\n"


def _diagnostic(check: str, path: str, offset: int, replacements: list[tuple[str, int, int, str]], folder: str) -> str:
    lines = [
        f"  - DiagnosticName:  {check}",
        "    DiagnosticMessage:",
        "      Message:         'said'",
        f"      FilePath:        './{path}'",
        f"      FileOffset:      {offset}",
    ]
    if replacements:
        lines.append("      Replacements:")
        for name, at, length, text in replacements:
            lines += [
                f"        - FilePath:        './{name}'",
                f"          Offset:          {at}",
                f"          Length:          {length}",
                f"          ReplacementText: {json.dumps(text)}",
            ]
    else:
        lines.append("      Replacements:    []")
    return "\n".join([*lines, "    Level:           Warning", f"    BuildDirectory:  '{folder}'"])


def _export(*diagnostics: str) -> str:
    return "\n".join(["---", "MainSourceFile:  '/p/a.cpp'", "Diagnostics:", *diagnostics, ""])


def _on_disk(*files: pathlib.Path):
    """What the plugin gives `read`: a file's bytes, or None when it cannot read it."""
    known = {str(file) for file in files}

    def text_of(path: str) -> bytes | None:
        try:
            return pathlib.Path(path).read_bytes() if path in known else None
        except OSError:
            return None

    return text_of


def _hunks(fix) -> list[tuple[str, str, str]]:
    """Each one's file, its lines, and what they become."""
    seen = []
    for hunk in fix.hunks:
        new = hunk.old
        for start, end, said in sorted(hunk.changes, reverse=True):
            new = new[:start] + said + new[end:]
        seen.append((pathlib.Path(hunk.path).name, hunk.old, new))
    return seen


def _made(fixes, text: str) -> tuple[str, int]:
    """The text with them, and how many were left."""
    made = tidy_fixes.made(fixes, lambda _path: text)
    assert len(made.done) + made.left == len(fixes)
    return next(iter(made.texts.values()), text), made.left


def _read(tmp_path, text: str | bytes, *diagnostics: list[tuple[int, int, str]]):
    """The fixes of an export whose replacements are (offset, length, text), of a file that holds `text`."""
    source = tmp_path / "a.h"
    source.write_bytes(text if isinstance(text, bytes) else text.encode())
    said = _export(*(_diagnostic("bugprone-x", "a.h", some[0][0], [("a.h", *each) for each in some], str(tmp_path)) for some in diagnostics))
    return tidy_fixes.read(said, _on_disk(source))


def test_the_export_clang_tidy_writes_is_read_word_for_word(tmp_path):
    header = tmp_path / "a.h"
    header.write_text(HEADER, encoding="utf-8", newline="\n")  # the export counts the bytes of a file whose lines end with "\n"
    [fix] = tidy_fixes.read(EXPORT.replace("/tmp/p", str(tmp_path)), _on_disk(header))
    assert (fix.check, fix.path, fix.line, fix.column) == ("performance-unnecessary-value-param", str(header), 2, 31)
    assert _hunks(fix) == [("a.h", "void Champion::set(std::string s) {", "void Champion::set(const std::string& s) {")]
    assert _made([fix], HEADER) == ("// ab ééé\n#include <string>\nvoid Champion::set(const std::string& s) {\n", 0)


def test_two_replacements_in_one_line_make_one_hunk(tmp_path):
    [fix] = _read(tmp_path, "int a = 1 + 2;\n", [(8, 1, "one"), (12, 1, "two")])
    assert _hunks(fix) == [("a.h", "int a = 1 + 2;", "int a = one + two;")]
    assert _made([fix], "int a = 1 + 2;\n") == ("int a = one + two;\n", 0)


def test_replacements_in_two_files_are_two_hunks(tmp_path):
    header, source = tmp_path / "a.h", tmp_path / "a.cpp"
    header.write_text("int a;\n", encoding="utf-8")
    source.write_text("int b;\n", encoding="utf-8")
    said = _export(_diagnostic("bugprone-x", "a.h", 4, [("a.h", 4, 1, "x"), ("a.cpp", 4, 1, "y")], str(tmp_path)))
    [fix] = tidy_fixes.read(said, _on_disk(header, source))
    assert _hunks(fix) == [("a.h", "int a;", "int x;"), ("a.cpp", "int b;", "int y;")]


def test_replacements_on_lines_that_touch_make_one_hunk(tmp_path):
    text = "int a;\nint b;\nint c;\n"
    [fix] = _read(tmp_path, text, [(4, 1, "x"), (11, 1, "y")])
    assert _hunks(fix) == [("a.h", "int a;\nint b;", "int x;\nint y;")]
    assert _made([fix], text) == ("int x;\nint y;\nint c;\n", 0)


def test_a_file_with_windows_line_ends(tmp_path):
    [fix] = _read(tmp_path, b"int a;\r\nint b;\r\n", [(8, 0, "// one\ntwo\n"), (12, 1, "c")])
    assert _hunks(fix) == [("a.h", "int b;", "// one\ntwo\nint c;")]
    assert _made([fix], "int a;\nint b;\n") == ("int a;\n// one\ntwo\nint c;\n", 0)


def test_letters_beyond_ascii_and_a_file_that_is_no_utf_8(tmp_path):
    [fix] = _read(tmp_path, "s = \"\U0001f600\"; int a;\n", [(16, 1, "b")])
    assert _made([fix], "s = \"\U0001f600\"; int a;\n") == ("s = \"\U0001f600\"; int b;\n", 0)
    [fix] = _read(tmp_path, b"// \xe9t\xe9\nint a; // \xe9\n", [(11, 1, "b")])
    assert _hunks(fix) == [("a.h", "int a; // \ufffd", "int b; // \ufffd")]


def test_lines_added_above_are_taken_in(tmp_path):
    [fix] = _read(tmp_path, "int a;\nint b;\n", [(11, 1, "c")])
    assert _made([fix], "// a\n" * 500 + "int a;\nint b;\n") == ("// a\n" * 500 + "int a;\nint c;\n", 0)


def test_a_line_changed_since_is_left(tmp_path):
    [fix] = _read(tmp_path, "int a;\nint b;\n", [(11, 1, "c")])
    assert _made([fix], "int a;\nint be;\n") == ("int a;\nint be;\n", 1)


def test_of_two_same_lines_the_one_it_was_for_changes(tmp_path):
    [fix] = _read(tmp_path, "int a;\nint b;\nint a;\n", [(18, 1, "c")])
    assert _made([fix], "int a;\nint b;\nint a;\n") == ("int a;\nint b;\nint c;\n", 0)
    assert _made([fix], "int b;\nint a;\nint b;\nint a;\n") == ("int b;\nint a;\nint b;\nint c;\n", 0)


def test_the_other_one_does_not_change_when_that_one_was_edited(tmp_path):
    [fix] = _read(tmp_path, "int a;\nint b;\nint a;\n", [(18, 1, "c")])
    assert _made([fix], "int a;\nint b;\nint x;\n") == ("int a;\nint b;\nint x;\n", 1)
    [fix] = _read(tmp_path, "{\nint a;\n}\n{\nint a;\n}\n", [(17, 1, "c")])  # between the same lines too
    assert _made([fix], "{\nint a;\n}\n{\nint x;\n}\n") == ("{\nint a;\n}\n{\nint x;\n}\n", 1)


def test_one_more_of_the_same_line_and_the_lines_around_tell_which(tmp_path):
    [fix] = _read(tmp_path, "int a;\nint b;\nint a;\n", [(18, 1, "c")])
    now = "int a;\nint d;\nint a;\nint b;\nint a;\n"
    assert _made([fix], now) == ("int a;\nint d;\nint a;\nint b;\nint c;\n", 0)


def test_an_insertion_at_the_end_of_the_file(tmp_path):
    [fix] = _read(tmp_path, "int a;\n", [(7, 0, "int b;\n")])
    assert _made([fix], "int a;\n") == ("int a;\nint b;\n", 0)


def test_fixes_of_the_same_letters_are_not_mixed(tmp_path):
    text = "int a;\nint b;\nint a;\nint b;\n"
    fixes = _read(tmp_path, text, [(4, 1, "x")], [(4, 1, "y"), (11, 1, "z")], [(4, 1, "x"), (11, 1, "w")])
    assert _made(fixes, text) == ("int x;\nint w;\nint a;\nint b;\n", 1)


def test_braces_one_around_the_other(tmp_path):
    text = "if (a)\n  for (;;)\n    f();\ng();\n"
    fixes = _read(tmp_path, text, [(6, 0, " {"), (26, 0, "\n}")], [(17, 0, " {"), (26, 0, "\n  }")])
    assert _made(fixes, text) == ("if (a) {\n  for (;;)\n    f();\n}\ng();\n", 1)  # the other at the next check
    apart = "if (a)\n  f();\nelse\n  g();\n"
    fixes = _read(tmp_path, apart, [(6, 0, " {"), (13, 0, "\n}")], [(18, 0, " {"), (25, 0, "\n}")])
    assert _made(fixes, apart) == ("if (a) {\n  f();\n}\nelse {\n  g();\n}\n", 0)


def test_the_same_include_is_added_once_and_the_same_brace_is_not(tmp_path):
    text = "f(0); f(1);\n"
    fixes = _read(tmp_path, text, [(0, 0, "#include <a>\n"), (2, 1, "a")], [(0, 0, "#include <a>\n"), (8, 1, "b")])
    assert _made(fixes, text) == ("#include <a>\nf(a); f(b);\n", 0)
    fixes = _read(tmp_path, text, [(2, 1, "a"), (11, 0, "}")], [(8, 1, "b"), (11, 0, "}")])
    assert _made(fixes, text) == ("f(a); f(1);}\n", 1)


def test_the_commas_left_alone_go(tmp_path):
    text = "A() : a(1), b(2) {}\n"
    fixes = _read(tmp_path, text, [(6, 4, "")], [(12, 4, "")])
    assert _made(fixes[:1], text) == ("A() : b(2) {}\n", 0)
    assert _made(fixes[1:], text) == ("A() : a(1) {}\n", 0)
    assert _made(fixes, text) == ("A() {}\n", 0)


def test_where_the_lines_below_are_then(tmp_path):
    text = "int a;\nint b;\nint c;\nint d;\n"
    fixes = _read(tmp_path, text, [(7, 0, "// one\n// two\n"), (11, 1, "x")], [(20, 7, "")])
    made = tidy_fixes.made(fixes, lambda _path: text)
    path = str(tmp_path / "a.h")
    assert made.texts == {path: "int a;\n// one\n// two\nint x;\nint c;\n"}
    assert [made.line_now(path, line) for line in range(3)] == [0, 1, 4] and made.line_now("other.h", 2) == 2


def test_a_replacement_out_of_its_file_leaves_the_diagnostic_out(tmp_path):
    source = tmp_path / "a.h"
    source.write_text("int a;\n", encoding="utf-8")
    said = _export(_diagnostic("bugprone-x", "a.h", 4, [("a.h", 40, 1, "x")], str(tmp_path)))
    assert tidy_fixes.read(said, _on_disk(source)) == []
    said = _export(_diagnostic("bugprone-x", "a.h", 4, [("other.h", 0, 1, "x")], str(tmp_path)))
    assert tidy_fixes.read(said, _on_disk(source)) == []


def test_overlapping_replacements_leave_the_diagnostic_out(tmp_path):
    source = tmp_path / "a.h"
    source.write_text("int abc;\n", encoding="utf-8")
    said = _export(_diagnostic("bugprone-x", "a.h", 4, [("a.h", 4, 2, "x"), ("a.h", 5, 2, "y")], str(tmp_path)))
    assert tidy_fixes.read(said, _on_disk(source)) == []


def test_what_is_no_yaml_is_read_as_nothing(tmp_path):
    source = tmp_path / "a.h"
    source.write_text("int a;\n", encoding="utf-8")
    assert tidy_fixes.read("", _on_disk(source)) == []
    assert tidy_fixes.read("Diagnostics: [", _on_disk(source)) == []
    assert tidy_fixes.read("- a\n- b\n", _on_disk(source)) == []
    assert tidy_fixes.read("x" * (tidy_fixes.MOST_BYTES + 1), _on_disk(source)) == []


def test_a_fix_that_was_kept_as_json_is_read_back(tmp_path):
    source = tmp_path / "a.h"
    source.write_text("int a;\n", encoding="utf-8")
    said = _export(_diagnostic("bugprone-x", "a.h", 4, [("a.h", 4, 1, "b")], str(tmp_path)))
    [fix] = tidy_fixes.read(said, _on_disk(source))
    assert tidy_fixes.fix_of(json.loads(json.dumps(fix))) == fix
    assert tidy_fixes.fix_of(None) is None
    assert tidy_fixes.fix_of({"check": "x"}) is None
    assert tidy_fixes.fix_of(["bugprone-x", str(source)]) is None


def test_five_thousand_fixes_in_one_file_are_quick(tmp_path):
    source = tmp_path / "a.h"
    lines = [f"int a{number};\n" for number in range(5000)]
    source.write_text("".join(lines), encoding="utf-8", newline="\n")  # the offsets count the bytes of "\n" lines
    offsets, at = [], 0
    for line in lines:
        offsets.append(at + 4)
        at += len(line)
    said = _export(*(_diagnostic("bugprone-x", "a.h", offset, [("a.h", offset, 1, "b")], str(tmp_path)) for offset in offsets))
    started = time.thread_time()  # the work of this thread: a busy computer (other tests, a build) does not make it slower
    fixes = tidy_fixes.read(said, _on_disk(source))
    text, left = _made(fixes, "".join(lines))
    assert (left, text) == (0, "".join(line.replace("a", "b") for line in lines))
    assert time.thread_time() - started < 5  # about 1 s on an M-series Mac


def test_what_cannot_be_read_is_left(tmp_path):
    def text_of(path):
        raise FileNotFoundError(path)

    fixes = _read(tmp_path, "int a;\n", [(4, 1, "b")])
    assert tidy_fixes.made(fixes, text_of) == tidy_fixes.Made({}, [], 1, {})


def test_a_change_out_of_its_lines_is_no_fix():
    good = ["x", "a.cpp", 0, 0, [["a.cpp", "ab", [[0, 1, "c"]], 0, 1, None, None, True]]]
    assert tidy_fixes.fix_of(good).hunks[0].old == "ab"
    good[4][0][2] = [[1, 9, "c"]]
    assert tidy_fixes.fix_of(good) is None
