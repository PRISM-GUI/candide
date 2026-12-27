"""What clang-tidy would change: what the check keeps of it on each problem, and what an agent makes of it, with a clang-tidy in its place."""

import json
import os
import subprocess
import sys

import pytest

from candide.core import clang_tidy, tidy_fixes
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder
from candide.plugins import clang_tidy_check
from candide.plugins.build_plugin import CHECK_SOURCE, BuildPlugin
from candide.plugins.meson_jobs import Finished

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the stand-in is a script")

TIDY = '''\
import json, pathlib, sys
said = json.loads(pathlib.Path(__file__).with_name("speaks.json").read_text())
export = pathlib.Path(next(word.split("=", 1)[1] for word in sys.argv if word.startswith("--export-fixes=")))
speaks = said.get(pathlib.PurePath(sys.argv[-1]).name, {})
export.write_text(speaks.get("export", ""))
print("\\n".join(speaks.get("lines", [])))
'''

HEADER = "struct Champion {\n    void set(std::string s);\n};\n"
_BRACKET = " [performance-unnecessary-value-param]"


class _Runs:
    """The jobs of a build without one: the program runs, and what it said is kept."""

    def run(self, name, argv, cwd, cancellable=False, title="", **how):
        ended = subprocess.run(argv, cwd=cwd, capture_output=True, encoding="utf-8", errors="replace")
        return Finished(ended.returncode, False, 0.0, tuple([*ended.stdout.splitlines(), *ended.stderr.splitlines()]))


class _Check(clang_tidy_check.ClangTidyCheck):
    """What the plugin does with the check, the jobs of the test being its own."""

    _replace_facts = BuildPlugin._replace_facts

    def __init__(self, core):
        self._core = core
        self._jobs = _Runs()
        self._most_at_once = 1


def _diagnostic(check: str, path: str, offset: int, replacements: list[tuple[str, int, int, str]], folder: str) -> str:
    lines = [
        f"  - DiagnosticName:  {check}",
        "    DiagnosticMessage:",
        "      Message:         'said'",
        f"      FilePath:        './{path}'",
        f"      FileOffset:      {offset}",
        "      Replacements:",
    ]
    for name, at, length, text in replacements:
        lines += [
            f"        - FilePath:        './{name}'",
            f"          Offset:          {at}",
            f"          Length:          {length}",
            f"          ReplacementText: {json.dumps(text)}",
        ]
    return "\n".join([*lines, "    Level:           Warning", f"    BuildDirectory:  '{folder}'"])


def _export(*diagnostics: str) -> str:
    return "\n".join(["---", "MainSourceFile:  'a.cpp'", "Diagnostics:", *diagnostics, ""])


def _fake(tmp_path, says: dict) -> str:
    """clang-tidy in its place: for each file it is given, what `says` has of that name."""
    place = tmp_path / "bin"
    place.mkdir(exist_ok=True)
    (place / "speaks.json").write_text(json.dumps(says), encoding="utf-8")
    program = place / "clang-tidy"
    program.write_text(f"#!{sys.executable} -I\n{TIDY}", encoding="utf-8")
    program.chmod(0o755)
    return str(program)


def _core(tmp_path, says: dict, sources: dict[str, str], monkeypatch):
    """A project whose build compiles `sources`, with a clang-tidy in its place."""
    root = tmp_path / "p"
    (root / "build").mkdir(parents=True)
    (root / "third_party").mkdir()
    (root / "third_party" / "c.h").write_text("int c;\n", encoding="utf-8")
    for name, text in sources.items():
        (root / name).write_text(text, encoding="utf-8")
    (root / "compile_commands.json").write_text(json.dumps([{"directory": str(root), "file": name, "arguments": ["c++"]} for name in sources]))
    Trust().trust(root)
    program = _fake(tmp_path, says)
    monkeypatch.setattr(clang_tidy, "program", lambda _root: program)
    core = open_workspace(root)
    core.workspace.set_active_build(BuildFolder(root / "build", "build", None, []))
    return core


def test_a_fix_is_on_the_problem_it_is_for(tmp_path, monkeypatch):
    line = HEADER.split("\n")[1]
    start = len(HEADER.split("\n")[0]) + 1
    type_at, name_at = line.index("std::string"), line.index("s);")
    a_h = str(tmp_path / "p" / "a.h")
    fixes = _export(_diagnostic(
        "performance-unnecessary-value-param", "a.h", start + name_at, [("a.h", start + type_at, 0, "const "), ("a.h", start + type_at + 11, 0, "&")], str(tmp_path / "p")
    ))
    said = {"lines": [f"{a_h}:2:{name_at + 1}: warning: the parameter 's' is copied{_BRACKET}"], "export": fixes}
    core = _core(tmp_path, {"a.cpp": said, "b.cpp": said}, {"a.h": HEADER, "a.cpp": '#include "a.h"\n', "b.cpp": '#include "a.h"\n'}, monkeypatch)
    try:
        _Check(core).check()
        facts = {fact.location.path: fact for fact in core.facts.all("diagnostic") if fact.source == CHECK_SOURCE}
        assert set(facts) == {"a.h"}
        fix = tidy_fixes.fix_of(facts["a.h"].data["fix"])
        assert fix.check == "performance-unnecessary-value-param" and fix.column == name_at
        assert [(hunk.path, hunk.old, hunk.changes) for hunk in fix.hunks] == [("a.h", line, ((type_at, type_at, "const "), (type_at + 11, type_at + 11, "&")))]
    finally:
        core.close()


def test_a_fix_that_changes_a_library_of_the_project_is_left_out(tmp_path, monkeypatch):
    d_cpp = str(tmp_path / "p" / "d.cpp")
    says = {"d.cpp": {
        "lines": [f"{d_cpp}:1:5: warning: says [bugprone-narrowing-conversions]"],
        "export": _export(_diagnostic("bugprone-narrowing-conversions", "d.cpp", 4, [("third_party/c.h", 4, 1, "x")], str(tmp_path / "p"))),
    }}
    core = _core(tmp_path, says, {"d.cpp": "int d;\n"}, monkeypatch)
    try:
        _Check(core).check()
        [fact] = [fact for fact in core.facts.all("diagnostic") if fact.source == CHECK_SOURCE]
        assert fact.location.path == "d.cpp" and "fix" not in fact.data
    finally:
        core.close()


@pytest.fixture
def two_of_a_kind(tmp_path, monkeypatch):
    root = tmp_path / "p"
    says = {
        name: {
            "lines": [f"{root / name}:1:5: warning: says [bugprone-x]"],
            "export": _export(_diagnostic("bugprone-x", name, 4, [(name, 4, 1, "b")], str(root))),
        }
        for name in ("a.cpp", "b.cpp")
    }
    core = _core(tmp_path, says, {"a.cpp": "int a;\n", "b.cpp": "int a;\n"}, monkeypatch)
    _Check(core).check()
    try:
        yield core
    finally:
        core.close()


def test_an_agent_makes_the_one_it_was_told_about(two_of_a_kind, tmp_path):
    assert two_of_a_kind.commands.run("cpp.fix_check", path="a.cpp", line=1) == "Fixed 1 place in 1 file"
    assert (tmp_path / "p" / "a.cpp").read_text(encoding="utf-8") == "int b;\n"
    assert (tmp_path / "p" / "b.cpp").read_text(encoding="utf-8") == "int a;\n"


def test_an_agent_makes_all_of_a_kind(two_of_a_kind, tmp_path):
    assert two_of_a_kind.commands.run("cpp.fix_check", path="a.cpp", line=1, check="bugprone-x", all_like_it=True) == "Fixed 2 places in 2 files"
    assert [(tmp_path / "p" / name).read_text(encoding="utf-8") for name in ("a.cpp", "b.cpp")] == ["int b;\n", "int b;\n"]


def test_a_line_changed_since_it_was_checked_is_left_alone(two_of_a_kind, tmp_path):
    (tmp_path / "p" / "a.cpp").write_text("int z;\n", encoding="utf-8")
    said = two_of_a_kind.commands.run("cpp.fix_check", path="a.cpp", line=1, check="bugprone-x", all_like_it=True)
    assert said == "Fixed 1 place in 1 file; 1 left, its lines changed: check again"
    assert (tmp_path / "p" / "a.cpp").read_text(encoding="utf-8") == "int z;\n"
    assert (tmp_path / "p" / "b.cpp").read_text(encoding="utf-8") == "int b;\n"


def test_the_problems_that_were_fixed_go_and_unsaved_edits_are_not_written_over(two_of_a_kind, tmp_path):
    core, a = two_of_a_kind, tmp_path / "p" / "a.cpp"
    core.documents.open("a.cpp")
    core.documents.change("a.cpp", "// typed\nint a;\n")
    assert core.commands.run("cpp.fix_check", path="a.cpp", line=1) == "refused: unsaved edits in a.cpp"
    assert a.read_text(encoding="utf-8") == "int a;\n"
    assert core.commands.run("cpp.fix_check", path="b.cpp", line=1) == "Fixed 1 place in 1 file"
    assert [fact.location.path for fact in core.facts.all("diagnostic") if fact.source == CHECK_SOURCE] == ["a.cpp"]


def test_the_problems_below_follow_their_lines_and_a_file_that_cannot_be_written_is_said(tmp_path, monkeypatch):
    root, text = tmp_path / "p", "int a;\nint c;\n"
    says = {name: {
        "lines": [f"{root / name}:1:5: warning: says [bugprone-x]", f"{root / name}:2:5: warning: says [bugprone-y]"],
        "export": _export(_diagnostic("bugprone-x", name, 4, [(name, 0, 0, "// one\n"), (name, 4, 1, "b")], str(root))),
    } for name in ("a.cpp", "b.cpp")}
    core = _core(tmp_path, says, {"a.cpp": text, "b.cpp": text}, monkeypatch)
    try:
        _Check(core).check()
        (root / "b.cpp").chmod(0o444)
        said = core.commands.run("cpp.fix_check", path="a.cpp", line=1, check="bugprone-x", all_like_it=True)
        assert said == "Fixed 1 place in 1 file; not written: b.cpp"
        found = sorted((fact.location.path, fact.location.range.start.line, fact.message) for fact in core.facts.all("diagnostic") if fact.source == CHECK_SOURCE)
        assert found == [("a.cpp", 2, "says [bugprone-y]"), ("b.cpp", 0, "says [bugprone-x]"), ("b.cpp", 1, "says [bugprone-y]")]
    finally:
        core.close()
