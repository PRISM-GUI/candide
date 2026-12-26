"""Go > Switch Code/Test."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace

FILES = {"src/names.py": "one = 1\n", "tests/test_names.py": "two = 2\n", "src/deep.py": "", "tests/test_all.py": "import deep\n", "src/alone.py": ""}


@pytest.fixture
def window(tmp_path):
    for name, text in FILES.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def _switch(window, app, path):
    window._post(lambda: window._open(path))
    app.wait_until(lambda: window.current_path == path, 5)
    window._post(lambda: window._go_chosen("Switch Code/Test"))


def test_to_the_test_and_back(window):
    with prism.headless(window, timeout=20) as app:
        _switch(window, app, "src/names.py")
        app.wait_until(lambda: window.current_path == "tests/test_names.py", 5)
        window._post(lambda: window._go_chosen("Switch Code/Test"))
        app.wait_until(lambda: window.current_path == "src/names.py", 5)


def test_to_the_test_that_imports_it(window):
    with prism.headless(window, timeout=20) as app:
        _switch(window, app, "src/deep.py")
        app.wait_until(lambda: window.current_path == "tests/test_all.py", 5)


def test_none_is_said(window):
    with prism.headless(window, timeout=20) as app:
        _switch(window, app, "src/alone.py")
        app.wait_until(lambda: window.status.value.startswith("No tests of alone.py"), 5)
