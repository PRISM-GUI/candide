"""The graph commands against the real language servers, through the real plugins: the fakes
elsewhere cannot show a request that never reaches the server."""
import pathlib
import shutil
import sys
import time

import pytest

from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.panels import Panels
from candide.core.workspace import Workspace
from candide.plugins import cpp_lang, python_lang, symbol_graph

PY = """\
class Base:
    def run(self):
        x = helper()
        return x


class Child(Base):
    def go(self):
        return self.run()


def helper():
    return 1
"""

CPP = """\
int helper() { return 1; }
struct Base {
  int run() { return helper(); }
};
struct Child : Base {
  int go() { return run(); }
};
"""


def _core(root):
    workspace = Workspace(root)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    return Core(workspace, documents, CodeModel(documents), Facts(None), Panels(), Commands(), languages)


@pytest.fixture
def project(tmp_path):
    core = _core(tmp_path)
    teardowns = [plugin.activate(core) for plugin in (python_lang, cpp_lang, symbol_graph)]
    yield core, tmp_path
    for teardown in reversed(teardowns):
        if callable(teardown):
            teardown()


def _names(core, relation, path, line, character):
    deadline = time.monotonic() + 60
    while True:
        out = core.commands.run(f"graph.{relation}", path=path, line=line, character=character)
        if out["status"] == "ok" and not out["partial"] or time.monotonic() > deadline:
            break
        time.sleep(0.5)
    assert out["status"] == "ok", out
    return sorted(item["name"] for item in out["items"])


needs_basedpyright = pytest.mark.skipif(
    not pathlib.Path(sys.executable).with_name("basedpyright-langserver").exists(),
    reason="no basedpyright",
)
needs_clangd = pytest.mark.skipif(shutil.which("clangd") is None, reason="no clangd")


@needs_basedpyright
@pytest.mark.timeout(120)
def test_python_method_callers_callees_and_members(project):
    core, root = project
    (root / "a.py").write_text(PY)
    core.documents.open("a.py")

    assert _names(core, "callers", "a.py", 1, 8) == ["go"]
    assert _names(core, "callees", "a.py", 1, 8) == ["helper"]
    assert _names(core, "supertypes", "a.py", 6, 6) == ["Base"]
    assert _names(core, "members", "a.py", 6, 6) == ["go"]
    assert _names(core, "members", "a.py", 1, 8) == []


@needs_clangd
@pytest.mark.timeout(120)
def test_cpp_method_callers_callees_and_classes(project):
    core, root = project
    (root / "a.cpp").write_text(CPP)
    core.documents.open("a.cpp")

    assert _names(core, "callers", "a.cpp", 2, 6) == ["go"]
    assert _names(core, "callees", "a.cpp", 2, 6) == ["helper"]
    assert _names(core, "supertypes", "a.cpp", 4, 7) == ["Base"]
    assert _names(core, "subtypes", "a.cpp", 1, 7) == ["Child"]
    assert _names(core, "members", "a.cpp", 4, 7) == ["go"]
