"""Coverage of a real C project built with b_coverage."""

import json
import pathlib
import shutil
import sys

import pytest

from candide.core.core import open_workspace
from candide.plugins import gcov_coverage, gcov_reader
from candide.plugins.gcov_reader import lines_run, merged
from candide.plugins.gcov_coverage import gcov_of, meson_compiler

needs_tools = pytest.mark.skipif(
    not all(map(shutil.which, ("meson", "ninja", "gcc", "gcov"))), reason="needs meson, ninja and gcc"
)
SOURCE = """\
int twice(int n)
{
    return 2 * n;
}

int unused(int n)
{
    return n;
}

int main(int argc, char **argv)
{
    (void)argv;
    return argc > 1 ? twice(argc) : 0;
}
"""
BUILD = """\
project('c', 'c')
exe = executable('a', 'src/a.c')
test('plain', exe)
test('twice', exe, args: ['x'], should_fail: true)
"""


@pytest.fixture
def core(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.c").write_text(SOURCE, encoding="utf-8")
    (tmp_path / "meson.build").write_text(BUILD, encoding="utf-8")
    opened = open_workspace(tmp_path)
    yield opened
    opened.close()


def _missed(core):
    (fact,) = core.facts.of("src/a.c", "coverage")
    return fact.data["missed"]


@needs_tools
@pytest.mark.parametrize("compiler", ["gcc", "clang"])
def test_the_lines_the_last_run_ran(core, monkeypatch, compiler):
    if not shutil.which(compiler) or compiler == "clang" and not shutil.which("llvm-cov"):
        pytest.skip(f"needs {compiler}")
    monkeypatch.setenv("CC", compiler)
    core.commands.run("meson.setup", name="b", options=["b_coverage=true"])
    answer = core.commands.run("meson.test")
    assert answer.exit_code == 0 and "% of the lines run" in str(answer)
    assert _missed(core) == [5, 7]
    core.commands.run("meson.test_one", name="plain")
    assert _missed(core) == [0, 2, 5, 7]  # what the run before ran is forgotten
    kept = core.facts.query("select complete from runs where source = 'meson.test' order by run")
    assert [row["complete"] for row in kept] == [True, False]


@needs_tools
def test_no_lines_without_b_coverage_and_a_word_without_gcov(core, monkeypatch):
    core.commands.run("meson.setup", name="b")
    assert "coverage" not in str(core.commands.run("meson.test")) and core.facts.of("src/a.c", "coverage") == []
    core.commands.run("meson.configure", name="b_coverage", value="true")
    found = shutil.which
    monkeypatch.setattr(gcov_coverage.shutil, "which", lambda name: None if "gcov" in name or name == "xcrun" else found(name))
    assert f"no coverage: {'xcrun' if sys.platform == 'darwin' else 'gcov'} is not installed" in str(core.commands.run("meson.test"))


def test_the_gcov_of_each_compiler():
    def told(kind, program):
        return json.dumps({"host": {"c": {"id": kind, "exelist": ["ccache", program]}}})

    there = lambda name: name
    assert gcov_of(*meson_compiler(told("gcc", "arm-none-eabi-gcc")), there) == ["arm-none-eabi-gcov"]
    assert gcov_of(*meson_compiler(told("gcc", "g++-14")), there) == ["gcov-14"]
    assert gcov_of(*meson_compiler(told("gcc", "g++-14")), lambda _name: None) == ["gcov"]
    assert gcov_of(*meson_compiler(told("gcc", "cc")), there) == ["gcov"]
    assert gcov_of(*meson_compiler(told("clang", "clang")), there)[-2:] == ["llvm-cov", "gcov"]
    assert gcov_of(*meson_compiler(None)) == ["gcov"]
    # beside the compiler, a path written as this system writes one: `/opt/bin/` only where `/` is the separator
    beside = str(pathlib.PurePath("/opt/bin/g++-14").with_name("gcov-14"))
    assert gcov_of("AppleClang", "/usr/bin/c++", there)[-1] == "gcov" and gcov_of("GNU", "/opt/bin/g++-14", there) == [beside]


GCOV = b"""\
        -:    0:Source:../src/a.hpp
        -:    0:Graph:a.gcno
        -:    1:// a template
        2:    2:int twice(T n) { return 2 * n; }
    #####:    3:int never();
    =====:    4:throw 1;
       1*:    5:x ? 1 : 2;
------------------
int twice<int>(int):
    #####:    2:int twice(T n) { return 2 * n; }
------------------
        -:    0:Source:generated.c
        1:    1:int g;
        -:    0:Source:../subprojects/lib/b.c
        1:    1:int b;
"""


GCOV_THAT_READS_ONE_CHUNK = """\
import sys

if any(argument.endswith("8.gcno") for argument in sys.argv[1:]):
    print("a.gcno:cannot open notes file", file=sys.stderr)
    raise SystemExit(1)
print("        -:    0:Source:../src/a.c")
print("        1:    1:int main(void) { return 0; }")
"""


def test_a_chunk_of_objects_gcov_could_not_read_is_said_rather_than_left_out(tmp_path):
    project = tmp_path / "project"
    build = project / "build"
    (project / "src").mkdir(parents=True)
    (project / "src" / "a.c").write_text("int main(void) { return 0; }\n", encoding="utf-8")
    build.mkdir()
    for at in range(9):  # two chunks of at most eight objects: one reads, the other does not
        (build / f"{at}.gcno").write_bytes(b"")
    gcov = tmp_path / "gcov.py"
    gcov.write_text(GCOV_THAT_READS_ONE_CHUNK, encoding="utf-8")
    report = tmp_path / "coverage.json"

    with pytest.raises(SystemExit) as stopped:
        gcov_reader.main(str(project), str(build), str(report), sys.executable, str(gcov))

    assert "cannot open notes file" in str(stopped.value) and not report.exists()


def test_gcovs_text_as_lines_of_the_projects_own_files(tmp_path):
    runs = lines_run(GCOV)
    assert runs["../src/a.hpp"] == {2: True, 3: False, 4: False, 5: True}
    other = {"../src/a.hpp": {3: True}}  # another object with the same header
    kept = merged([runs, other], str(tmp_path), str(tmp_path / "b"))
    assert kept == {"src/a.hpp": {2: True, 3: True, 4: False, 5: True}}
