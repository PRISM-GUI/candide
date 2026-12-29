"""Making a project's Python environment from the window. The real `python -m venv` or uv makes it; nothing is downloaded."""

import pathlib
import sys
from concurrent.futures import Future

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.python_env import uv_program
from candide.core.refused import is_refused
from candide.core.trust import Trust
from candide.plugins.python_envs import Lacks, TooOld
from candide.plugins.meson_jobs import RunResult
from candide.ui.offers import Offer
from candide.core.workspace import project_python
from candide.plugins.python_envs import Environment
from candide.ui import python_window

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


def test_the_package_one_works_on_is_proposed_among_several(tmp_path):
    for name in ("plots", "radio"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "pyproject.toml").write_text(f'[project]\nname = "{name}"\nversion = "1"\n[build-system]\nrequires = []\nbuild-backend = "setuptools.build_meta"\n')
        (tmp_path / name / "main.py").write_text("x = 1\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            window._post(lambda: window._open("radio/main.py"))
            app.wait_until(lambda: window.core.shown_file() == "radio/main.py")
            window._post(window._python.show)
            app.wait_until(lambda: window.py_popup.open)
            assert window.py_choices.value == "The folder has: plots, radio" and window.py_with.value == "radio"
            app.wait_until(lambda: "-e radio" in window.py_commands.value)
    finally:
        window.close()


@pytest.mark.skipif(uv_program() is None, reason="pip installs no group of dependencies alone")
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


def test_the_form_opened_while_an_environment_is_made_keeps_what_waits_for_it(window, monkeypatch):
    told = []
    waiting = lambda: told.append("after")
    envs = window._python._envs
    with prism.headless(window, timeout=20) as app:
        window._post(lambda: window._python.show(waiting))
        app.wait_until(lambda: window.py_popup.open)
        monkeypatch.setattr(type(envs), "making", property(lambda _self: True))
        window._post(window._python.show)
        app.wait_until(lambda: window.status.value == "The environment is being made: see its output")
        assert window._python._after is waiting


def test_making_the_environment_of_a_folder_not_trusted_yet_offers_to_open_it_again(window, tmp_path, monkeypatch):
    monkeypatch.setattr("candide.plugins.python_envs.creation", lambda *a, **k: _only_the_folder(*a, **k))
    monkeypatch.setattr(Trust, "trusts", lambda self, root: False)
    window.may_reopen = True
    with prism.headless(window, timeout=60) as app:
        window._post(window._python.show)
        app.wait_until(lambda: window.py_popup.open)
        window.py_go.value += 1
        app.wait_until(lambda: window.of_there.value and "opens again" in window.of_text.value, 10)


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


def _fake_environment(root, says: str):
    """A Python without pytest until something is installed in it."""
    folder = root / ".venv" / "bin"
    folder.mkdir(parents=True)
    (folder.parent / "pyvenv.cfg").write_text("version = 3.14.0\n")
    python = folder / "python"
    python.write_text(says)
    python.chmod(0o755)


_NO_PYTEST = """#!/bin/sh
here=$(dirname "$0")
echo "$@" >> "$here/asked"
case "$*" in *"pip install"*) [ -e "$here/offline" ] && echo "ERROR: no network" && exit 1; touch "$here/there"; exit 0;; esac
[ -e "$here/there" ] || { echo "$0: No module named pytest"; exit 1; }
echo ran >> "$here/ran"
"""


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands for Python")
def test_tests_without_pytest_offer_to_install_it_then_run(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.plugins.python_envs.uv_program", lambda: None)
    (tmp_path / "test_a.py").write_text("def test_x(): pass\n")
    _fake_environment(tmp_path, _NO_PYTEST)
    (tmp_path / ".venv" / "bin" / "offline").touch()
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            window.tests_run.value += 1
            app.wait_until(lambda: window.of_there.value, 10)
            assert "needs pytest" in window.of_text.value and window.of_yes.text == "Install it"
            window.of_yes.value += 1
            app.wait_until(lambda: window.status.value == "pytest is not installed: ERROR: no network", 10)
            (tmp_path / ".venv" / "bin" / "offline").unlink()
            window.tests_run.value += 1
            app.wait_until(lambda: window.of_there.value, 10)
            window.of_yes.value += 1
            app.wait_until(lambda: (tmp_path / ".venv" / "bin" / "ran").exists(), 10)
            assert "-m pip install pytest" in (tmp_path / ".venv" / "bin" / "asked").read_text()
    finally:
        window.close()


def _offers_for(window, app, modules):
    window._post(lambda: window._python.lacks("The tests need", modules, lambda: None))
    app.wait_until(lambda: modules[0] in window.of_text.value and window.of_there.value, 10)
    return window.of_yes.text


def test_failing_tests_without_an_environment_offer_to_make_one(window):
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: window.of_there.value)
        assert _offers_for(window, app, ("numpy",)) == "Create it\u2026"


def _a_quiet_environment(root, sees_the_system: bool = False):
    """An environment nothing runs but what an offer of the window tells."""
    folder = root / ".venv" / "bin"
    folder.mkdir(parents=True)
    (folder / "python").touch()
    (folder.parent / "pyvenv.cfg").write_text(f"version = 3.14.0\ninclude-system-site-packages = {'true' if sees_the_system else 'false'}\n")


def _the_modules_of_the_system(tmp_path, monkeypatch, modules, version: str = "3.14"):
    """The modules the packages of the system bring, in a folder of the test: no one asks the computer it runs on."""
    site = tmp_path / "system" / "site-packages"
    for module in modules:
        (site / module).mkdir(parents=True)
        (site / module / "__init__.py").touch()
    those = python_window.system_python.those_there
    monkeypatch.setattr(python_window.system_python, "version", lambda *_a: version)
    monkeypatch.setattr(python_window.system_python, "those_there", lambda asked, _folders=None: those(asked, (site,)))


def test_the_modules_that_only_the_systems_python_has_offer_an_environment_with_it(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "1"\n[project.optional-dependencies]\ndev = []\n')
    _a_quiet_environment(tmp_path)
    _the_modules_of_the_system(tmp_path, monkeypatch, ("rpm", "gi"))
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    made = []
    monkeypatch.setattr(window, "_run_command", lambda _name, **given: made.append(given) or _done("Python 3.14 in .venv"))
    try:
        with prism.headless(window, timeout=30) as app:
            assert _offers_for(window, app, ("rpm", "gi")) == "Make it"
            assert window.of_text.value == "The tests need rpm, gi, which only the system's own Python has: Candide can make the environment with it (Python 3.14)."
            window.of_yes.value += 1
            app.wait_until(lambda: made, 10)
            assert made[0]["include"] == ["dev"] and made[0]["version"] == "" and made[0]["install_project"] and made[0]["system_packages"]
    finally:
        window.close()


def test_a_module_of_the_system_is_offered_with_the_package_that_brings_it(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "1"\n')
    _a_quiet_environment(tmp_path, sees_the_system=True)  # it sees them already: only the package is offered
    _the_modules_of_the_system(tmp_path, monkeypatch, ())
    monkeypatch.setattr(python_window, "package_manager", lambda: "dnf")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    typed = []
    monkeypatch.setattr(window._terminals, "type", lambda command: typed.append(command))
    try:
        with prism.headless(window, timeout=30) as app:
            assert _offers_for(window, app, ("rpm",)) == "In a terminal"
            assert window.of_text.value == "The tests need rpm, which comes with a package of the system: sudo dnf install python3-rpm"
            assert window.of_no.text == "Not now"
            window.of_yes.value += 1
            app.wait_until(lambda: typed == ["sudo dnf install python3-rpm"], 10)
    finally:
        window.close()


@pytest.mark.parametrize(("requires", "sees"), [("<3.14", False), (">=3.12", True)])
def test_what_would_not_help_is_not_offered(tmp_path, monkeypatch, requires, sees):
    """Another Python than the project takes, and a package that is there already."""
    (tmp_path / "pyproject.toml").write_text(f'[project]\nname = "demo"\nversion = "1"\nrequires-python = "{requires}"\n')
    _a_quiet_environment(tmp_path, sees_the_system=sees)
    _the_modules_of_the_system(tmp_path, monkeypatch, ("rpm",))
    monkeypatch.setattr(python_window, "package_manager", lambda: "dnf")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            window._post(lambda: window._python.lacks("The tests need", ("rpm",), lambda: None))
            window._post(lambda: window.status.__setattr__("value", "seen"))
            app.wait_until(lambda: window.status.value == "seen", 10)
            assert not window.of_there.value
    finally:
        window.close()


def test_the_rpm_of_pypi_that_is_there_is_not_offered_again(tmp_path, monkeypatch):
    """It only leads to that of the system, which the project's environment may see."""
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "1"\ndependencies = ["rpm"]\n')
    _a_quiet_environment(tmp_path)
    there = tmp_path / ".venv/lib/python3.14/site-packages/rpm-0.5.0.dist-info"
    there.mkdir(parents=True)
    (there / "METADATA").write_text("Metadata-Version: 2.1\nName: rpm\nVersion: 0.5.0\n")
    _the_modules_of_the_system(tmp_path, monkeypatch, ("rpm",))
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            assert _offers_for(window, app, ("rpm",)) == "Make it"
    finally:
        window.close()


def test_a_module_that_is_nowhere_of_the_system_is_offered_nothing(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "1"\n')
    _a_quiet_environment(tmp_path)
    _the_modules_of_the_system(tmp_path, monkeypatch, ("rpm",))
    monkeypatch.setattr(python_window, "package_manager", lambda: "dnf")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            window._post(lambda: window._python.lacks("The tests need", ("nowhere_at_all",), lambda: None))
            window._post(lambda: window.status.__setattr__("value", "seen"))
            app.wait_until(lambda: window.status.value == "seen", 10)
            assert not window.of_there.value
    finally:
        window.close()


def _run(window, app, path):
    window._post(lambda: window._open(path))
    app.wait_until(lambda: window.current_path == path, 10)
    window._post(window._runs.file)


def test_an_older_python_is_proposed_for_a_module_python_no_longer_has(window, tmp_path, monkeypatch):
    monkeypatch.setattr("candide.ui.python_window.uv_program", lambda: "uv")
    (tmp_path / "app.py").write_text("import imp\n")
    said = "The environment is not ready: ModuleNotFoundError: No module named 'imp'"
    with prism.headless(window, timeout=30) as app:
        app.wait_until(lambda: window.of_there.value)
        _run(window, app, "app.py")
        app.wait_until(lambda: "The program needs imp, which Python no longer has since 3.12" in window.of_text.value, 20)
        assert window.of_yes.text == "Use 3.11\u2026"
        window.of_yes.value += 1
        app.wait_until(lambda: window.py_popup.open)
        assert window.py_version.value == "3.11"
        monkeypatch.setattr(window, "_run_command", lambda *_a, **_k: _done(said))
        window.py_version.value = ""
        window.py_go.value += 1
        app.wait_until(lambda: window.of_text.value.startswith("The project needs imp") and not window.py_popup.open, 10)
        said = "The environment is not ready: AttributeError: module 'pkgutil' has no attribute 'ImpImporter'"  # an old package that is built
        window._post(window._python.show)
        app.wait_until(lambda: window.py_popup.open)
        window.py_go.value += 1
        app.wait_until(lambda: window.of_text.value.startswith("The project needs pkgutil.ImpImporter, which Python no longer has since 3.12"), 10)
        window.core.python_envs.too_old = TooOld("matplotlib 3.2.2", "3.8")
        window._post(window._python.show)
        app.wait_until(lambda: window.py_popup.open)
        window.py_go.value += 1
        app.wait_until(lambda: window.of_yes.text == "Use 3.8\u2026" and window.of_text.value.startswith("matplotlib 3.2.2, which the project asks for"), 10)
        window.core.python_envs.too_old, window.core.python_envs.lacks = None, Lacks("psycopg2", "libpq", "sudo dnf install libpq-devel")
        said, typed = "The environment is not ready: Error: pg_config executable not found.", []
        monkeypatch.setattr(window._terminals, "type", lambda command: typed.append(command))
        window._post(window._python.show)
        app.wait_until(lambda: window.py_popup.open)
        window.py_go.value += 1
        app.wait_until(lambda: window.of_text.value == "psycopg2 is compiled here, and needs libpq: sudo dnf install libpq-devel", 10)
        window.of_yes.value += 1
        app.wait_until(lambda: typed == ["sudo dnf install libpq-devel"], 10)


def test_the_python_that_uv_may_not_get_unasked_is_offered(window, monkeypatch):
    """Fedora's uv is set up so."""
    monkeypatch.setattr("candide.ui.python_window.uv_program", lambda: "uv")
    asked = []
    monkeypatch.setattr(window, "_run_command", lambda _name, **given: asked.append(given) or _done("The environment is not ready"))
    with prism.headless(window, timeout=30) as app:
        window.core.python_envs.to_fetch = "3.14.2"
        window._post(lambda: window._python.show(lambda: None))
        app.wait_until(lambda: window.py_popup.open)
        window.py_version.value = "3.14.2"
        window.py_go.value += 1
        app.wait_until(lambda: window.of_yes.text == "Get it", 10)
        assert window._python._after is not None  # what waits for the environment still does
        assert window.of_text.value == "This needs Python 3.14.2, which is not on this computer: uv can download it, for you alone."
        window.core.python_envs.to_fetch = ""
        window.of_yes.value += 1
        app.wait_until(lambda: len(asked) == 2, 10)
        assert asked[0]["version"] == "3.14.2" and asked[1] == {**asked[0], "download_python": True}


def test_a_newer_uv_is_offered_to_the_project_that_asks_for_it(window, monkeypatch):
    """As pydantic's: uv refuses it whatever it is asked."""
    asked, got = [], []
    monkeypatch.setattr(window, "_run_command", lambda _name, **given: asked.append(given) or _done("The environment is not ready"))
    monkeypatch.setattr(python_window.tools, "install", got.append)
    with prism.headless(window, timeout=30) as app:
        window.core.python_envs.newer_uv = "0.13.14"
        window._post(lambda: window._python.show(lambda: None))
        app.wait_until(lambda: window.py_popup.open)
        window.py_go.value += 1
        app.wait_until(lambda: window.of_yes.text == "Get it", 10)
        assert window.of_text.value == "This project asks for uv 0.13.14 or newer, and yours is older: Candide can get the newest for itself."
        window.core.python_envs.newer_uv = ""
        window.of_yes.value += 1
        app.wait_until(lambda: len(asked) == 2, 10)
        assert got == ["uv>=0.13.14"] and asked[0] == asked[1]


def test_a_python_that_needs_no_compiling_is_offered_while_it_compiles(tmp_path, monkeypatch):
    """As numpy 2.1.2 with Python 3.14."""
    (tmp_path / "requirements.txt").write_text("numpy==2.1.2\n")
    Trust().trust(tmp_path)
    slow = "import time; print('   Building numpy==2.1.2', flush=True); time.sleep(60)"
    versions = []

    def creation(folder, _project, *, version="", **_given):
        versions.append(version)
        return [[sys.executable, "-c", "print('made')" if version == "3.13" else slow]]

    monkeypatch.setattr("candide.plugins.python_envs.creation", creation)
    monkeypatch.setattr("candide.plugins.python_envs.ready_made.last_python", lambda *_package: "3.13")
    monkeypatch.setattr("candide.plugins.python_envs.version_of", lambda _python: "3.14.1")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=60) as app:
            window._post(window._python.show)
            app.wait_until(lambda: window.py_popup.open and window.py_ready.value)
            window.py_go.value += 1
            app.wait_until(lambda: "python.compiled" in window._offers._waiting, 20)
            offer = window._offers._waiting["python.compiled"]
            assert offer.text == "numpy 2.1.2 is being compiled, which takes minutes: the newest Python with it ready is 3.13." and offer.button == "Use 3.13"
            window._post(offer.act)
            app.wait_until(lambda: versions[-1] == "3.13" and not window._python._envs.making, 20)
            app.wait_until(lambda: "python.compiled" not in window._offers._waiting, 10)
            assert "made" in window.core.output.last("build")[1]
    finally:
        window.close()


def _done(result):
    done = Future()
    done.set_result(result)
    return done


def test_a_program_without_a_package_it_imports_offers_it(window, tmp_path, monkeypatch):
    (tmp_path / "app.py").write_text("import nowhere_at_all\n")
    (tmp_path / "wrong.py").write_text("raise ValueError(\"No module named 'x'\")\n")
    (tmp_path / "alone.py").write_text("# /// script\n# dependencies = []\n# ///\nimport nowhere_at_all\n")
    asked = []
    with prism.headless(window, timeout=30) as app:
        app.wait_until(lambda: window.of_there.value)
        lacks = window._python.lacks
        monkeypatch.setattr(window._python, "lacks", lambda *told, **more: asked.append(told[:2]) or lacks(*told, **more))
        for path in ("wrong.py", "alone.py", "app.py"):
            _run(window, app, path)
            app.wait_until(lambda: window.core.output.failed("run") or window.status.value.startswith(path), 20)
        app.wait_until(lambda: window.of_text.value.startswith("The program needs nowhere_at_all, and the project has no Python environment"), 20)
        assert asked == [("The program needs", ("nowhere_at_all",))]


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands for Python")
def test_tests_that_do_not_find_the_project_offer_to_install_it(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.plugins.python_envs.uv_program", lambda: None)
    (tmp_path / "pyproject.toml").write_text('[build-system]\nbuild-backend = "hatchling.build"\n[project]\nname = "demo"\nversion = "1"\n')
    (tmp_path / "src" / "demo").mkdir(parents=True)
    _fake_environment(tmp_path, _NO_PYTEST)
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            window._post(lambda: window._python.lacks("The tests need", ("numpy",), lambda: None))  # its package may have another name
            assert _offers_for(window, app, ("demo", "numpy")) == "Install it"
            window.of_yes.value += 1
            app.wait_until(lambda: window.status.value == "The project is installed", 10)
            assert "-m pip install -e ." in (tmp_path / ".venv" / "bin" / "asked").read_text()
    finally:
        window.close()


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands for Python")
def test_what_the_tests_lack_is_offered_as_the_project_names_it(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.plugins.python_envs.uv_program", lambda: None)
    monkeypatch.setattr("candide.ui.python_window.uv_program", lambda: None)
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "1"\n[project.optional-dependencies]\ncli = ["cyclopts>=4"]\nx = ["ddt"]\n')
    _fake_environment(tmp_path, _NO_PYTEST)
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            window._post(lambda: window._offers.make(Offer("waiting", "Something older.", "Do it", lambda: None)))
            app.wait_until(lambda: window.of_text.value == "Something older.")
            assert _offers_for(window, app, ("ddt", "cyclopts", "unknown")) == "Install"
            assert "need ddt, cyclopts, not in" in window.of_text.value and window.of_text.value.endswith("pip install ddt 'cyclopts>=4'")
            window.of_yes.value += 1
            app.wait_until(lambda: window.status.value == "ddt, cyclopts are installed", 10)
            app.wait_until(lambda: window.of_text.value == "Something older.")
            assert "-m pip install ddt cyclopts>=4" in (tmp_path / ".venv" / "bin" / "asked").read_text()
    finally:
        window.close()


def test_a_package_is_never_installed_in_candides_own_python(window):
    with pytest.raises(ValueError, match="no Python environment"):
        window.core.python_envs.install("pytest")
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: window.of_there.value)
        window.of_no.value += 1  # an environment, not now
        app.wait_until(lambda: not window.of_there.value)
        window._post(lambda: window._python.offer_package("pytest", lambda: None))
        app.wait_until(lambda: window.of_yes.text == "Create one\u2026")
        window.of_yes.value += 1
        app.wait_until(lambda: window.py_popup.open)


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands for Python")
def test_the_offer_of_a_package_shows_its_command(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.ui.python_window.uv_program", lambda: "/home/me/bin/uv")
    (tmp_path / "requirements.txt").touch()
    _fake_environment(tmp_path, "#!/bin/sh\nexit 1\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            window._post(lambda: window._python.offer_package("ipykernel", lambda: None))
            command = "uv pip install --python .venv/bin/python ipykernel"
            app.wait_until(lambda: window.of_text.value.endswith(command) and window.of_yes.text == "Install it", 10)
    finally:
        window.close()


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands for Python")
def test_the_status_bar_stops_an_install(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.plugins.python_envs.uv_program", lambda: None)
    (tmp_path / "requirements.txt").touch()
    _fake_environment(tmp_path, "#!/bin/sh\nsleep 60\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            window._post(lambda: window._python._install("pytest", then=lambda: None))
            app.wait_until(lambda: window.py_state.text == "Stop installing", 10)
            window.py_state.value += 1
            app.wait_until(lambda: window.py_state.text == "Python 3.14.0" and window.status.value == "Stopped", 10)
            assert not window.py_popup.open
    finally:
        window.close()


def test_dependencies_that_changed_are_offered_and_installed_in_one_click(window, monkeypatch):
    envs = window.core.python_envs
    asked = []
    monkeypatch.setattr(envs, "update", lambda: asked.append(1) or "The project's dependencies are installed")
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: window.of_there.value)
        envs.look = lambda: None
        envs._look = lambda: None
        envs.current = Environment(pathlib.Path("/p/.venv/bin/python"), "3.14.0", outdated=True)
        window._post(window._python.refresh)
        app.wait_until(lambda: "dependencies changed" in window.of_text.value)
        assert window.py_state.text == "Python 3.14.0 (out of date)"
        window.of_yes.value += 1
        app.wait_until(lambda: asked and window.status.value.endswith("are installed"))


def test_a_folder_that_is_no_environment_is_said(window, tmp_path):
    with prism.headless(window, timeout=20) as app:
        window._post(lambda: window._python._browsed([str(tmp_path)], ""))
        app.wait_until(lambda: "is not a Python environment" in window.status.value)


def test_without_uv_the_form_offers_it(window, monkeypatch):
    monkeypatch.setattr("candide.ui.python_window.uv_program", lambda: None)
    with prism.headless(window, timeout=20) as app:
        window._post(window._python.show)
        app.wait_until(lambda: window.py_popup.open and window.py_no_uv.value)
        window.py_get_uv.value += 1
        app.wait_until(lambda: window.su_popup.open and not window.py_popup.open)


def test_the_python_panel_comes_when_the_project_becomes_a_python_one(tmp_path):
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: "python" in window.layout.closed, 5)
            assert "Python" not in str(window._menu_bar._shown["view_menu"]) and not window.py_there.value
            (tmp_path / "requirements.txt").write_text("numpy\n")
            app.wait_until(lambda: "python" not in window.layout.closed and "Python" in str(window._menu_bar._shown["view_menu"]), 10)
            assert "python" in {entry["name"] for entry in window.layout.auto_hidden}
            app.wait_until(lambda: "no environment" in window.of_text.value, 5)
            window._post(window._kept_layout.reset_layout)
            window._post(lambda: window._reveal_panel("python"))
            app.wait_until(lambda: window.layout.auto_open == "python", 5)
    finally:
        window.close()


def test_packages_an_environment_lacks_are_named_and_installed_in_one_click(window, monkeypatch):
    envs, asked = window.core.python_envs, []
    monkeypatch.setattr(envs, "update", lambda: asked.append(1) or "done")
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: window.of_there.value)
        envs.look = envs._look = lambda: None
        envs.current = Environment(pathlib.Path("/p/shared/bin/python"), "3.14.0", outdated=True, lacking=("a>1", "b", "c", "d", "e"), is_project=True)
        window._post(window._python.refresh)
        app.wait_until(lambda: "(shared) does not have: a>1, b, c, d and 1 more." in window.of_text.value)
        assert window.py_state.text == "Python 3.14.0 (packages missing)"
        window.of_yes.value += 1
        app.wait_until(lambda: asked and window.status.value == "done")


def test_another_folder_is_asked_for_in_the_systems_window(window, monkeypatch):
    asked = []
    monkeypatch.setattr(prism, "choose_files", lambda _done, **how: asked.append(how["kind"]))
    window._python._browse()
    assert asked == ["folder"]


_MATURIN = '[build-system]\nbuild-backend = "maturin"\n[project]\nname = "demo-py"\nversion = "1"\n'


@pytest.mark.parametrize("module, more, there", [("demo_py", "", True), ("demo", "", False), ("demo._core", '[tool.maturin]\nmodule-name = "demo._core"\n', True)])
@pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands for Python")
def test_the_module_written_in_rust_is_built_when_the_tests_need_it(tmp_path, monkeypatch, module, more, there):
    monkeypatch.setattr("candide.plugins.maturin.uv_program", lambda: None)
    (tmp_path / "pyproject.toml").write_text(_MATURIN + more)
    (tmp_path / "Cargo.toml").write_text('[package]\nname = "demo"\nversion = "0.1.0"\n')
    _fake_environment(tmp_path, _NO_PYTEST)
    bin = tmp_path / ".venv" / "bin"
    if there:
        (bin / "maturin").write_text(f'#!/bin/sh\necho "$@ in $VIRTUAL_ENV" > "{tmp_path}/built"\n')
        (bin / "maturin").chmod(0o755)
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            assert _offers_for(window, app, (module,)) == "Build it"
            assert ("maturin develop" if there else "pip install -e .") in window.of_text.value
            window.of_yes.value += 1
            app.wait_until(lambda: window.status.value == "The Rust module is installed", 10)
            assert (tmp_path / "built").read_text().startswith(f"develop in {tmp_path}/.venv") if there else "-e ." in (bin / "asked").read_text()
    finally:
        window.close()


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands for Python")
@pytest.mark.parametrize("system, file, switch", [("cmake", "CMakeLists.txt", "cmake.use_environment"), ("meson", "meson.build", "meson.reconfigure")])
def test_a_build_with_another_python_is_offered_the_environment(tmp_path, monkeypatch, system, file, switch):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "1"\ndependencies = ["numpy"]\n')
    (tmp_path / file).write_text("project(demo NONE)\n" if system == "cmake" else "project('demo')\n")
    _fake_environment(tmp_path, _NO_PYTEST)
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    ran, used = [], ["/usr/bin/python3.15"]
    run = window.core.commands.run

    def stand_in(name, /, **given):
        if name == f"{system}.python":
            return used[0]
        if name == f"{system}.build":
            ran.append(name)
            return RunResult(system, 1, False, 1.0, not_found=("numpy",)) if len(ran) == 1 else RunResult(system, 0, False, 1.0)
        if name == switch:
            ran.append(name)
            used[0] = str(tmp_path / ".venv/bin/python3")
            return RunResult(system, 0, False, 1.0)
        return run(name, **given)

    monkeypatch.setattr(window.core.commands, "run", stand_in)
    try:
        with prism.headless(window, timeout=30) as app:
            window._post(lambda: window._run_command(f"{system}.build", worker=window.core.builder))
            app.wait_until(lambda: window.of_there.value and window.of_text.value.startswith("The build needs numpy. The build uses /usr/bin/python3.15, not"), 10)
            window.of_yes.value += 1
            app.wait_until(lambda: ran == [f"{system}.build", switch, f"{system}.build"], 10)
            window._post(window._python.check_build)
            app.wait_until(lambda: "/usr/bin/python3.15" not in window.of_text.value or not window.of_there.value, 10)
    finally:
        window.close()


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands for Python")
def test_a_build_that_needs_an_older_python_goes_on_with_it(tmp_path, monkeypatch):
    """CMake keeps the Python it found first: once the older environment is there, the build is told to use it, not offered it again."""
    (tmp_path / "CMakeLists.txt").write_text("project(demo NONE)\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    ran, used = [], ["/usr/bin/python3.15"]
    run = window.core.commands.run

    def stand_in(name, /, **given):
        if name == "cmake.python":
            return used[0]
        if name in ("cmake.build", "cmake.use_environment", "python.create_environment"):
            ran.append((name, given.get("version", "")))
        if name == "cmake.build":
            return RunResult("cmake", 0, False, 1.0) if ".venv" in used[0] else RunResult("cmake", 1, False, 1.0, not_found=("distutils",))
        if name == "cmake.use_environment":
            used[0] = str(tmp_path / ".venv/bin/python3")
            return RunResult("cmake", 0, False, 1.0)
        if name == "python.create_environment":
            _fake_environment(tmp_path, _NO_PYTEST)
            (tmp_path / ".venv/pyvenv.cfg").write_text("version = 3.11.18\n")
            window._python._envs.made = True
            window._python._envs.look()
            return "made"
        return run(name, **given)

    monkeypatch.setattr(window.core.commands, "run", stand_in)
    try:
        with prism.headless(window, timeout=30) as app:
            window._post(lambda: window._run_command("cmake.build", worker=window.core.builder))
            app.wait_until(lambda: window.of_there.value and "distutils, which Python no longer has since 3.12" in window.of_text.value, 10)
            window.of_yes.value += 1
            app.wait_until(lambda: window.py_popup.open and window.py_version.value == "3.11", 10)
            window._post(window._python._create)
            app.wait_until(lambda: len(ran) == 4, 10)
            assert ran == [("cmake.build", ""), ("python.create_environment", "3.11"), ("cmake.use_environment", ""), ("cmake.build", "")]
            app.wait_until(lambda: window.status.value.startswith("Build: done"), 10)
            assert not window.of_there.value or "distutils" not in window.of_text.value
    finally:
        window.close()


def test_a_folder_of_notebooks_gets_an_environment_when_one_is_needed_then_goes_on(tmp_path, monkeypatch):
    (tmp_path / "a.ipynb").write_text('{"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}')
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    installed, again = [], []
    monkeypatch.setattr(window._python._envs, "install", lambda *packages: installed.append(packages))
    try:
        with prism.headless(window, timeout=60) as app:
            window._post(lambda: window._python.offer_package("ipykernel", lambda: again.append(1)))
            app.wait_until(lambda: window.of_there.value and window.of_yes.text == "Create one\u2026", 10)
            window.of_yes.value += 1
            app.wait_until(lambda: window.py_popup.open and window.py_ready.value)
            assert "begins empty" in window.py_choices.value and len(window.py_commands.value.splitlines()) == 1
            window.py_go.value += 1
            app.wait_until(lambda: again == [1], 60)
            assert installed == [("ipykernel",)] and project_python(tmp_path).is_relative_to(tmp_path)
            window._post(lambda: window._python.lacks("This needs", ("matplotlib", "nowhere_at_all"), lambda: None))
            app.wait_until(lambda: window.of_there.value and "This needs matplotlib," in window.of_text.value, 10)
            imports = lambda: ("matplotlib", "scipy", "also_nowhere")  # noqa: E731
            window._post(lambda: window._python.lacks("This needs", ("matplotlib",), lambda: None, imports=imports))
            app.wait_until(lambda: "This needs matplotlib, scipy, not in" in window.of_text.value and window.of_text.value.endswith(" matplotlib scipy"), 10)
    finally:
        window.close()


def test_what_the_code_imports_is_offered_once_the_environment_of_a_project_that_declares_nothing_is_made(tmp_path, monkeypatch):
    for name, text in {"laws/__init__.py": "", "laws/flux.py": "import numexpr, nowhere_at_all\nfrom laws import grid\n", "laws/grid.py": "import numpy\n", "run.py": "import laws.flux, os\n"}.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    installed = []
    monkeypatch.setattr(window._python._envs, "install", lambda *packages: installed.append(packages))
    try:
        with prism.headless(window, timeout=60) as app:
            window._post(window._python.show)
            app.wait_until(lambda: window.py_popup.open and window.py_ready.value)
            assert "is offered next" in window.py_choices.value
            window.py_go.value += 1
            app.wait_until(lambda: "The project's code imports" in window.of_text.value, 60)
            assert "numexpr" in window.of_text.value and "nowhere" not in window.of_text.value
            window.of_yes.value += 1
            app.wait_until(lambda: installed, 10)
            assert sorted(installed[0]) == ["numexpr", "numpy"]
    finally:
        window.close()


def test_packages_that_come_are_seen_by_the_language_server(window, tmp_path, monkeypatch):
    packages = tmp_path / ".venv" / "lib" / "python3.12" / "site-packages"
    packages.mkdir(parents=True)
    (tmp_path / ".venv" / "bin").mkdir()
    (tmp_path / ".venv" / "bin" / "python").touch()
    (tmp_path / ".venv" / "pyvenv.cfg").write_text("version = 3.12.1\n")
    restarted = []
    with prism.headless(window, timeout=30) as app:
        app.wait_until(lambda: window.py_state.text.startswith("Python 3.12.1"), 10)
        monkeypatch.setattr(window.core.code_model.provider_of("python"), "restart", lambda: restarted.append(1))
        (packages / "numpy").mkdir()
        app.wait_until(lambda: restarted == [1], 15)
