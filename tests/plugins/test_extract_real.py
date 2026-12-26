"""What the real clangd offers for Edit > Extract Variable and Extract Function."""

import shutil
import time

import pytest

from candide.core.location import Location, Position, Range
from candide.ui.extract_side import _WORDS, _is_one
from tests.plugins.test_symbol_graph_real import project  # noqa: F401

pytestmark = pytest.mark.skipif(shutil.which("clangd") is None, reason="clangd is not installed")


@pytest.mark.parametrize(("label", "start", "end"), [("Extract Variable", (1, 13), (1, 18)), ("Extract Function", (2, 4), (3, 11))])
def test_clangd_offers_one(project, label, start, end):  # noqa: F811
    core, root = project
    (root / "a.cpp").write_text("int f(int a) {\n    int b = (a + 1) * 2;\n    b += a;\n    b += 2;\n    return b;\n}\n")
    core.documents.open("a.cpp")
    here = Location("a.cpp", Range(Position(*start), Position(*end)))
    until = time.monotonic() + 30
    while not (offered := core.code_model.code_actions_async(here).result(30)) and time.monotonic() < until:
        time.sleep(0.3)
    assert len([action for action in offered if _is_one(action, _WORDS[label])]) == 1, [(action.title, action.kind) for action in offered]
