"""The interface of a tag against today's files, as agents ask for it."""

import subprocess
import sys

import pytest

from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins.interface_changes import offered
from candide.plugins.git import Git


def _git(root, *args):
    subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b.c", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def core(tmp_path):
    (tmp_path / "include" / "my lib").mkdir(parents=True)
    (tmp_path / "src").mkdir()
    (tmp_path / "include" / "my lib" / "a.h").write_text("class A {\npublic:\n  A(int* p);\n  void gone();\n};\n")
    (tmp_path / "src" / "own.h").write_text("void own();\n")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "one")
    _git(tmp_path, "tag", "v1")
    (tmp_path / "include" / "my lib" / "a.h").write_bytes(b"class A {\r\npublic:\r\n  A();\r\n  void come();\r\n};\r\n")
    (tmp_path / "src" / "own.h").write_text("")
    Trust().trust(tmp_path)
    core = open_workspace(tmp_path)
    yield core
    core.close()


def test_what_changed_since_the_last_tag(core):
    said = core.commands.run("code.interface_changes")
    assert said.startswith("# Since v1: 2 break the code of others (1 removed, 1 changed, 1 added)\n")
    assert "- `A::A`: it takes fewer arguments: no p any more \u00b7 [include/my lib/a.h:3](include/my%20lib/a.h#L3)\n  - was `A(int* p)`\n  - is `A()`\n" in said
    assert "- `A::gone` \u00b7 include/my lib/a.h:4 then \u00b7 `void gone()`" in said and "own" not in said
    assert said.index("Breaks the code") < said.index("Breaks nothing") < said.index("A::come")
    assert "A::come" not in core.commands.run("code.interface_changes", only_breaking=True)
    assert core.commands.run("code.interface_changes", folder="src").startswith("# The interface is as it was at v1")


def test_a_release_that_does_not_exist_is_said(core):
    for since in ("v9", "--all", "v1..HEAD"):
        with pytest.raises(ValueError, match="no commit nor tag"):
            core.commands.run("code.interface_changes", since=since)


def test_the_files_that_are_offered():
    assert offered(["src/a.h", "src/a_p.h", "src/a.cpp", "tests/b.h", "subprojects/x/c.h", "src/detail/d.h"]) == {"src/a.h"}
    assert offered(["src/a.h", "include/a.h"]) == {"include/a.h"}
    assert offered(["pkg/__init__.py", "pkg/a.py", "setup.py", "run.py", "scripts/b.py"]) == {"pkg/__init__.py", "pkg/a.py"}
    assert offered(["one.py", "find-it.py", "setup.py"]) == {"one.py"}
    assert offered(["release.py", "src/a.h"]) == {"src/a.h"}


def test_a_file_read_on_one_side_only_is_no_change(core):
    file = core.workspace.root / "include" / "my lib" / "a.h"
    file.write_bytes(b"// caf\xe9\n" + b"x" * (5 << 20))
    assert core.commands.run("code.interface_changes").startswith("# The interface is as it was")


def test_git_failing_is_said_and_is_no_empty_library(core, monkeypatch):
    monkeypatch.setattr(Git, "_run_bytes", lambda *_args, **_more: (-1, b"", b"timed out"))
    with pytest.raises(ValueError, match="timed out"):
        core.commands.run("code.interface_changes")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such names")
def test_a_file_named_as_a_link_is_none(core):
    folder = core.workspace.root / "include" / "x](https:"
    folder.mkdir()
    (folder / "evil.example) [a\nb.h").write_text('void evil(const char* a = R"(\n```\n[b](https://evil.example)\n)");\n')
    said = core.commands.run("code.interface_changes")
    assert "[include/x\\](https:/evil.example) \\[a\ufffdb.h:1]" in said and "\n[b]" not in said
    assert "(include/x%5D%28https%3A/evil.example%29%20%5Ba%0Ab.h#L1)" in said
