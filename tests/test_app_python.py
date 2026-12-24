"""Making a project's Python environment from the window. The real `python -m venv` or uv makes it; nothing is downloaded."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.refused import is_refused
from candide.core.trust import Trust
from candide.core.workspace import project_python

OFFER = "python.environment"


@pytest.fixture
def window(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "1"\n[project.optional-dependencies]\ndev = []\ndocs = []\n')
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def test_a_python_project_without_an_environment_gets_an_offer_once(window, tmp_path):
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: window.of_there.value)
        assert "no environment" in window.of_text.value and window.py_state.text == "No Python environment"
        assert "Python Environment\u2026" in window.run_menu.items
        window.of_no.value += 1
        app.wait_until(lambda: not window.of_there.value)
        assert is_refused(tmp_path, OFFER)
        window._post(window._python.refresh)
        window._post(lambda: window.status.__setattr__("value", "seen"))
        app.wait_until(lambda: window.status.value == "seen")
        assert not window.of_there.value and window.py_there.value


def test_the_form_shows_the_commands_and_makes_the_environment(window, tmp_path, monkeypatch):
    # what follows the environment would go on the web
    monkeypatch.setattr("candide.plugins.python_envs.creation", lambda *a, **k: _only_the_folder(*a, **k))
    with prism.headless(window, timeout=60) as app:
        app.wait_until(lambda: window.of_there.value)
        window.of_yes.value += 1
        app.wait_until(lambda: window.py_popup.open)
        assert window.py_with.value == "dev" and "dev, docs" in window.py_choices.value
        assert ".venv" in window.py_commands.value and window.py_ready.value
        window.py_with.value = "nope"
        app.wait_until(lambda: not window.py_ready.value)
        assert "nope" in window.py_commands.value
        window.py_with.value = "docs"
        app.wait_until(lambda: window.py_ready.value)
        window.py_go.value += 1
        app.wait_until(lambda: window.py_state.text.startswith("Python 3"), 60)
        app.wait_until(lambda: window.status.value.endswith("in .venv"), 20)
        assert project_python(tmp_path).is_relative_to(tmp_path)
        assert not window.of_there.value


def _only_the_folder(*args, **more):
    from candide.core.python_env import creation

    return creation(*args, **more)[:1]


def test_an_environment_made_elsewhere_withdraws_the_offer_and_restarts_the_server(window, tmp_path, monkeypatch):
    restarted = []
    provider = window.core.code_model.provider_of("python")
    monkeypatch.setattr(provider, "restart", lambda: restarted.append(1))
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: window.of_there.value)
        (tmp_path / "env" / "bin").mkdir(parents=True)
        (tmp_path / "env" / "bin" / "python").touch()
        (tmp_path / "env" / "pyvenv.cfg").write_text("version = 3.12.1\n")
        app.wait_until(lambda: not window.of_there.value and restarted, 10)
        assert window.py_state.text == "Python 3.12.1"


def test_nothing_is_offered_nor_made_in_a_folder_not_trusted(tmp_path):
    (tmp_path / "requirements.txt").touch()
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: window.py_there.value)
            assert not window.of_there.value
            with pytest.raises(ValueError, match="trust"):
                window.core.commands.run("python.create_environment")
            window.py_state.value += 1
            app.wait_until(lambda: window.py_popup.open)
            assert "Trust" in window.py_go.text
    finally:
        window.close()
    assert not (tmp_path / ".venv").exists()
