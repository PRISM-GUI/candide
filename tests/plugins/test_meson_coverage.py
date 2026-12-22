"""Coverage of a real C project built with b_coverage."""

import json
import shutil

import pytest

from candide.core.core import open_workspace
from candide.plugins import meson_coverage
from candide.plugins.meson_coverage import gcov_of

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
@pytest.mark.skipif(not shutil.which("gcovr"), reason="needs gcovr")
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
def test_no_lines_without_b_coverage_and_a_word_without_gcovr(core, monkeypatch):
    core.commands.run("meson.setup", name="b")
    assert "coverage" not in str(core.commands.run("meson.test")) and core.facts.of("src/a.c", "coverage") == []
    core.commands.run("meson.configure", name="b_coverage", value="true")
    found = shutil.which
    monkeypatch.setattr(meson_coverage.shutil, "which", lambda name: None if name == "gcovr" else found(name))
    assert "no coverage: gcovr is not installed" in str(core.commands.run("meson.test"))


def test_the_gcov_of_each_compiler():
    def told(kind, program):
        return json.dumps({"host": {"c": {"id": kind, "exelist": ["ccache", program]}}})

    there = lambda name: name
    assert gcov_of(told("gcc", "arm-none-eabi-gcc"), there) == ["arm-none-eabi-gcov"]
    assert gcov_of(told("gcc", "g++-14"), there) == ["gcov-14"]
    assert gcov_of(told("gcc", "g++-14"), lambda _name: None) == ["gcov"]
    assert gcov_of(told("gcc", "cc"), there) == ["gcov"]
    assert gcov_of(told("clang", "clang"), there)[-2:] == ["llvm-cov", "gcov"]
    assert gcov_of(None) == ["gcov"]
