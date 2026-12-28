"""clang-tidy's own fixes in the window: Quick Fix at the caret, all of a kind, the menu of Problems, and a line that changed since."""

import concurrent.futures

import prism
import pytest

from candide.app import build_window
from candide.core import tidy_fixes
from candide.core.core import open_workspace
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.trust import Trust
from candide.plugins.build_plugin import CHECK_SOURCE

pytestmark = pytest.mark.timeout(60)

CHECK = "performance-unnecessary-value-param"
HEADER = "struct Champion {\n    void set(std::string s);\n};\n"
SECOND = "struct Other {\n    void draw(std::string s);\n};\n"


def _done(value):
    future = concurrent.futures.Future()
    future.set_result(value)
    return future


def _fact(path: str, line: int, old: str, new: str, column: int = 13) -> Fact:
    fix = tidy_fixes.Fix(CHECK, path, line, column, (tidy_fixes.Hunk(path, old, ((0, len(old), new),), 0, 1, None, None, True),))
    at = Position(line, column)
    data = {"severity": "warning", "column": column, "fix": fix}
    return Fact("diagnostic", Location(path, Range(at, at)), CHECK_SOURCE, None, f"the parameter 's' is copied [{CHECK}]", data=data)


@pytest.fixture
def window(tmp_path, monkeypatch):
    (tmp_path / "a.h").write_text(HEADER, encoding="utf-8")
    (tmp_path / "b.h").write_text(SECOND, encoding="utf-8")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    monkeypatch.setattr(window.core.code_model, "code_actions_async", lambda _loc: _done([]))
    try:
        with prism.headless(window, timeout=30) as app:
            window.app = app
            window.core.facts.replace(CHECK_SOURCE, "a.h", [_fact("a.h", 1, "    void set(std::string s);", "    void set(const std::string& s);")])
            window.core.facts.replace(CHECK_SOURCE, "b.h", [_fact("b.h", 1, "    void draw(std::string s);", "    void draw(const std::string& s);")])
            window._post(lambda: window._open("a.h"))
            app.wait_until(lambda: window.current_path == "a.h" and len(window.problems_source.all()) == 2, 20)
            window._post(lambda: window._documents["a.h"].set_caret(1, 0))
            app.wait_until(lambda: window._documents["a.h"].caret == (1, 0), 20)
            yield window
    finally:
        window.close()


def test_quick_fix_at_the_caret_offers_the_fix_and_all_of_its_kind(window):
    window._post(window._changing.quick_fix)
    window.app.wait_until(lambda: window.quick_results.to_list()[:2] == ["Fix: the parameter 's' is copied", f"Fix all 2 of {CHECK}"], 20)


def test_the_fix_is_made_and_the_problem_goes(window):
    document = window._documents["a.h"]
    window._post(window._changing.quick_fix)
    window.app.wait_until(lambda: window.quick_results.to_list()[:2] == ["Fix: the parameter 's' is copied", f"Fix all 2 of {CHECK}"], 20)
    window._post(window._quick.accept)
    window.app.wait_until(lambda: document.text == "struct Champion {\n    void set(const std::string& s);\n};\n", 20)
    assert window.status.value == "Fixed 1 place in 1 file"
    assert [fact.message for fact in window.core.facts.of("a.h", "diagnostic") if fact.source == CHECK_SOURCE] == []


def test_all_of_that_kind_are_made_at_once(window, tmp_path):
    window._post(window._changing.quick_fix)
    window.app.wait_until(lambda: len(window.quick_results.to_list()) > 1, 20)
    window._post(lambda: window._quick.open_row(1))
    window.app.wait_until(lambda: (tmp_path / "b.h").read_text(encoding="utf-8") == "struct Other {\n    void draw(const std::string& s);\n};\n", 20)
    assert window._documents["a.h"].text == "struct Champion {\n    void set(const std::string& s);\n};\n"
    assert window.status.value == "Fixed 2 places in 2 files"


def test_a_line_that_changed_since_the_check_is_left_alone(window):
    document = window._documents["a.h"]
    window._post(lambda: document.replace((1, 4), (1, 12), "void sett"))
    window.app.wait_until(lambda: "void sett(std::string s);" in document.text, 20)
    window._post(window._changing.quick_fix)
    window.app.wait_until(lambda: len(window.quick_results.to_list()) > 1, 20)
    window._post(window._quick.accept)
    window.app.wait_until(lambda: window.status.value.startswith("Nothing was fixed"), 20)
    assert window.status.value == "Nothing was fixed; 1 left, its lines changed: check again"
    assert "void sett(std::string s);" in document.text


def test_the_menu_of_problems_puts_them_first(window):
    source, wait = window.problems_source, window.app.wait_until
    node = source.child_at(source.root_at(0), 0)
    window._post(lambda: setattr(window.problems, "selected", node))
    wait(lambda: window.problems.selected == node, 20)
    items = []
    window._post(lambda: items.append(window._marks.problems_menu_items()))
    wait(lambda: items, 20)
    assert items[0][:3] == ["Fix: the parameter 's' is copied", f"Fix all 2 of {CHECK}", "-"]
    window._post(lambda: window._marks.problems_menu_choice(items[0][1]))
    wait(lambda: window._documents["a.h"].text == "struct Champion {\n    void set(const std::string& s);\n};\n", 20)
