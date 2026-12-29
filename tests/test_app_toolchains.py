"""The window on a Go and on a Node project: the menus, the panel, the Tests panel and the offer to install packages."""

import json
import os

import prism
import pytest
from conftest import menu_items, write_program
from tests_helpers_toolchain import GO, NODE, needs_go, write

from candide.app import build_window
from candide.core.core import open_workspace

GO_TEST, NODE_TEST = "geo/geo_test.go::", "test/sum.test.mjs::"


@pytest.fixture
def opened(tmp_path):
    windows = []

    def open_it(files, **how):
        windows.append(build_window(open_workspace(write(tmp_path, files, **how))))
        return windows[-1]

    yield open_it
    for window in windows:
        window.close()


def _items(window, menu):
    return [item["text"] for item in menu_items(window, menu)]


def _panel_items(window, label):
    source = window.tests_source
    window.tests_rows.selected = next(node for node in map(source._id, source._under) if source.key_of(node) == label)
    return window._tests._menu()


def _targets(window):
    source = window.meson_targets_source
    return [(source.label(node), source.note(node)) for node in map(source.root_at, range(source.root_count()))]


@needs_go
def test_a_go_project(opened):
    window = opened(GO)
    with prism.headless(window, timeout=170) as app:
        app.wait_until(lambda: window._tests._known(), 60)
        assert _items(window, "build_menu") == ["Build", "Build Target\u2026", "Run Test\u2026", "Check the Code", "Cancel"]
        assert "Go" in _items(window, "view_menu") and "Debug Target\u2026" in _items(window, "debug_menu") and "Run Target\u2026" in _items(window, "run_menu")
        assert _targets(window) == [("hello", "executable")] and window.meson_folder.value == "The project's programs"
        window._post(lambda: window._build_chosen("Check the Code"))
        app.wait_until(lambda: window.status.value.startswith("Check the Code: done"), 90)
        assert window.tests_counted.value and not window.tests_by_pytest.value
        window.tests_coverage.value = True
        window._post(window._tests.run)
        app.wait_until(lambda: window.tests_summary.value == "2 failed, 2 passed, 1 skipped", 90)
        app.wait_until(lambda: [fact.location.path for fact in window.core.facts.of("geo/geo.go", "coverage")], 10)
        assert _panel_items(window, GO_TEST + "TestArea")[:4] == ["Run", "Debug", "Profile", "Open"]
        failed = window._tests._known()[GO_TEST + "TestCases::two"]
        assert failed.message.startswith("no two") and window._tests._command_of(failed.id) == "go test -run '^TestCases$/^two$' ./geo"
        window._post(lambda: window._tests._open(failed))
        app.wait_until(lambda: window._current_line() == ("geo/geo_test.go", 19), 10)


def test_a_node_project(opened):
    window = opened(NODE)
    with prism.headless(window, timeout=170) as app:
        app.wait_until(lambda: window._tests._known(), 30)
        assert _items(window, "build_menu") == ["Build", "Cancel"] and "Node" in _items(window, "view_menu")
        assert "Run Target\u2026" in _items(window, "run_menu") and "Debug Target\u2026" in _items(window, "debug_menu")
        assert _targets(window) == [("build", "script"), ("hello", "script"), ("test", "script")] and "package.json" not in window.of_text.value
        window._post(lambda: window.meson_targets_source.activate(window.meson_targets_source.root_at(1)))
        app.wait_until(lambda: "hello" in window.run_lines.text and "exited with code 0" in window.status.value, 30)
        window._post(window._tests.run)
        app.wait_until(lambda: window.tests_summary.value == "1 failed, 2 passed, 1 skipped", 60)
        failed = window._tests._known()[NODE_TEST + "sum::fails (often)"]
        assert failed.failed_at == ("test/sum.test.mjs", 6)
        assert _panel_items(window, failed.id)[:3] == ["Run", "Debug", "Open"] and _panel_items(window, NODE_TEST + "sum")[0] == "Run"
        window._post(lambda: window._go_to_line("test/sum.test.mjs", 4))
        app.wait_until(lambda: window._current_line() == ("test/sum.test.mjs", 4), 10)
        began = []
        window._tests._start = lambda command, **arguments: began.append((command, arguments))
        window._tests.run_at_caret()
        assert began == [("node.test", {"names": [NODE_TEST + "sum::adds"], "coverage": False})]


def test_the_packages_of_folders_below(opened):
    window = opened({f"web/{name}": text for name, text in NODE.items()} | {"main.py": ""})
    with prism.headless(window, timeout=120) as app:
        app.wait_until(lambda: window._tests._known(), 30)
        assert _targets(window) == [("web: build", "script"), ("web: hello", "script"), ("web: test", "script")]
        window._post(lambda: window.meson_targets_source.activate(window.meson_targets_source.root_at(1)))
        app.wait_until(lambda: "hello" in window.run_lines.text and "exited with code 0" in window.status.value, 30)
        window._post(window._tests.run)
        app.wait_until(lambda: window.tests_summary.value == "1 failed, 2 passed, 1 skipped", 60)
        failed = window._tests._known()[f"web/{NODE_TEST}sum::fails (often)"]
        assert failed.failed_at == ("web/test/sum.test.mjs", 6) and window._tests._command_of(failed.id) == "cd web && npm test -- test/sum.test.mjs"


@needs_go
def test_the_go_modules_of_folders_below(opened):
    window = opened({f"api/{name}": text for name, text in GO.items()} | {"web/go.mod": "module example.com/web\n\ngo 1.21\n", "web/main.go": "package main\n\nfunc main() {}\n"})
    with prism.headless(window, timeout=120) as app:
        app.wait_until(lambda: _targets(window) == [("hello", "executable")], 60)
        assert window.meson_folder.value == "The programs of the module api" and "Go Module\u2026" in _items(window, "build_menu")
        window._post(lambda: window._build_chosen("Go Module\u2026"))
        app.wait_until(lambda: window.quick_open.open, 10)
        assert window._quick._labels == ["api", "web"]
        window._post(lambda: window._quick.open_row(1))
        app.wait_until(lambda: _targets(window) == [("web", "executable")], 60)
        assert window.meson_folder.value == "The programs of the module web"
        app.wait_until(lambda: window.meson_where.value == "web" and window.meson_where.options == ["api", "web"], 10)
        window.meson_where.value = "api"  # as picked in the panel's list
        app.wait_until(lambda: _targets(window) == [("hello", "executable")], 60)


def test_the_packages_are_offered_in_one_line(opened):
    files = {**NODE, "package.json": json.dumps({"scripts": {"test": "node --test"}, "dependencies": {"near": "file:./near"}}), "near/package.json": '{"name": "near", "version": "1.0.0"}'}
    window = opened(files)
    with prism.headless(window, timeout=120) as app:
        app.wait_until(lambda: "node.packages" in window._offers._waiting, 30)
        window._post(lambda: [window._offers.withdraw(key) for key in list(window._offers._waiting) if key != "node.packages"])
        app.wait_until(lambda: "package.json" in window.of_text.value, 10)
        assert window.of_text.value == "The packages that package.json asks for are not installed: npm install" and window.of_yes.text == "Install them"
        window._post(window._offers._accept)
        app.wait_until(lambda: (window.core.workspace.root / "node_modules/near").exists(), 60)
        app.wait_until(lambda: window.core.commands.run("node.lacks") == "", 30)
        app.wait_until(lambda: "node.packages" not in window._offers._waiting, 10)


def test_the_install_scripts_held_back_are_allowed_in_one_line(opened, tmp_path_factory, monkeypatch):
    tools = tmp_path_factory.mktemp("tools")
    refuses = (
        "import os, sys\n"  # Python, as no shell script runs as a program of its own on Windows
        "if sys.argv[1:2] == ['install']:\n"
        "    os.makedirs('node_modules', exist_ok=True)\n"
        "    print('Error: ERR_PNPM_IGNORED_BUILDS')\n"
        "    print('  Ignored build scripts: a@1, b@1, c@1, d@1, e@1, f@1')\n"
        "    sys.exit(1)\n"
        "with open('allowed.txt', 'w', encoding='utf-8') as file:\n"
        "    file.write(' '.join(sys.argv[1:]) + chr(10))\n"
    )
    write_program(tools, "pnpm", refuses)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    window = opened({**NODE, "package.json": json.dumps({"scripts": {"a": "b"}, "dependencies": {"a": "1"}}), "pnpm-lock.yaml": ""})
    with prism.headless(window, timeout=60) as app:
        app.wait_until(lambda: "node.packages" in window._offers._waiting, 30)
        window._post(lambda: window._offers._waiting["node.packages"].act())
        app.wait_until(lambda: "node.scripts" in window._offers._waiting, 30)
        offer = window._offers._waiting["node.scripts"]
        assert offer.text.startswith("pnpm did not run the install scripts of 6 packages,") and offer.button == "Choose\u2026"
        window._post(offer.act)
        app.wait_until(lambda: window.quick_open.open, 10)
        assert window._quick._labels == [*"abcdef", "All 6 of them"]
        window._post(lambda: window._quick.open_row(0))
        app.wait_until(lambda: window.core.commands.run("node.held_back") == [*"bcdef"], 30)
        app.wait_until(lambda: "of 5 packages" in window._offers._waiting["node.scripts"].text, 10)
        window._post(lambda: window._offers._waiting["node.scripts"].act())
        app.wait_until(lambda: window.quick_open.open, 10)
        window._post(lambda: window._quick.open_row(5))
        app.wait_until(lambda: "node.scripts" not in window._offers._waiting, 30)
        assert (window.core.workspace.root / "allowed.txt").read_text() == "approve-builds b c d e f\n"


@pytest.mark.parametrize("files, title", [(GO, "Go"), (NODE, "Node")])
def test_a_folder_that_is_not_trusted_says_what_is_off(opened, files, title):
    window = opened(files, trusted=False)
    with prism.headless(window, timeout=30) as app:
        app.wait_until(lambda: window.meson_untrusted.value, 10)
        assert window.meson_folder.value == f"{title} runs programs that the project brings."
        assert f"{title} runs programs" in window.trust_text.value and "node.packages" not in window._offers._waiting
