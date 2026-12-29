"""What fills a program and how deep its stack goes, with real compilers."""

import shutil
import sys

import pytest
from tests_helpers_toolchain import until

from candide.core.core import open_workspace
from candide.core.trust import Trust

pytestmark = [
    pytest.mark.timeout(120),
    pytest.mark.skipif(sys.platform != "linux" or shutil.which("make") is None or shutil.which("gcc") is None or shutil.which("nm") is None, reason="needs make, gcc and nm"),
]

MAIN = """#include <string.h>
int deep(int);
char buffer[30000] = {0};
static const int table[1000] = {1};
__attribute__((noinline)) int middle(int x) { volatile char b[400]; b[0] = x; return deep(x) + b[0]; }
int main(int c, char **v) { return middle(c) + table[c] + buffer[c]; }
"""
DEEP = "__attribute__((noinline)) int deep(int x) { volatile char b[3000]; for (int i = 0; i < x; ++i) b[i] = i; return b[x]; }\nint unused_file_function(void) { return 1; }\n"


@pytest.fixture
def project(tmp_path):
    """`project(compiler)`: opened, in a trusted folder, once its programs are known."""
    cores = []

    def make(compiler="gcc"):
        root = tmp_path / "project"
        (root / "src").mkdir(parents=True)
        (root / "Makefile").write_text(f"app: main.o src/deep.o\n\t{compiler} -o $@ $^\n%.o: %.c\n\t{compiler} -g -O1 -fstack-protector-all -c -o $@ $<\n")
        (root / "main.c").write_text(MAIN)
        (root / "src/deep.c").write_text(DEEP)
        Trust().trust(root)
        core = open_workspace(root)
        cores.append(core)
        until(lambda: (model := core.commands.run("make.model")) and model.targets)
        return core

    yield make
    for core in cores:
        core.close()


def test_what_fills_a_program(project):
    core = project()
    shown = []
    core.profiler.observe(lambda profile, asked: shown.append((profile.title, asked)))
    said = core.commands.run("run.sizes", target="app")
    assert " KB, " in said and shown == [("app", False)]
    profile = core.profiler.latest
    rows = {row.label: row for row in profile.rows}
    assert rows["buffer"].own == 30000 and rows["table"].own == 4000 and rows["deep"].function.line == 1
    assert rows["src/deep.c"].total >= rows["deep"].own and rows["src/deep.c"].own == 0
    assert any(stack[:3] == (".text: code", "src/", "src/deep.c") for stack, _ in profile.stacks)
    assert "buffer" in core.commands.run("run.hottest", limit=3)


def test_how_deep_the_stack_goes(project):
    core = project()
    result = core.commands.run("make.stack", target="app")
    assert result.exit_code == 0 and "bytes at the deepest" in result.note
    rows = {row.label: row for row in core.profiler.latest.rows}
    assert list(rows)[:3] == ["main", "middle", "deep"] and rows["main"].total > rows["middle"].total > rows["deep"].total >= 2800  # x86 lets the last one use 128 bytes more
    assert not rows["main"].is_least and rows["deep"].function.path == str(core.workspace.root / "src/deep.c")
    assert next(stack for stack, _ in core.profiler.latest.stacks if len(stack) == 3) == ("main", "middle", "deep")
    assert not list(core.workspace.root.rglob("*.ci")) and not list(core.workspace.root.rglob("*.su"))


@pytest.mark.skipif(shutil.which("clang") is None, reason="needs clang")
def test_clang_says_each_function_alone(project):
    core = project("clang")
    core.commands.run("make.stack", target="app")
    profile = core.profiler.latest
    assert "counted alone" in profile.note and profile.rows[0].label == "deep"


def test_what_is_not_there_is_said(project):
    core = project()
    assert "not an executable" in core.commands.run("run.sizes", target="nope")
    with pytest.raises(ValueError, match="not an executable"):
        core.commands.run("make.stack", target="nope")
    Trust().distrust(core.workspace.root)
    assert "trust this folder" in core.commands.run("run.sizes", target="app")
    with pytest.raises(ValueError, match="trust this folder"):
        core.commands.run("make.stack", target="app")
    assert core.profiler.latest is None
