"""Each build system of a project has its files' language server (#2): those that are not installed are offered, once per
project; Meson, which has none, is offered nothing."""

import prism
import pytest

from candide.app import build_window
from candide.core import server_choice
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.ui.offers import Offer

CMAKE = "Install neocmakelsp for CMake completion"


@pytest.fixture
def nothing_installed(monkeypatch):
    """No server of a build file is there: those of the test machine do not count."""
    monkeypatch.setattr(server_choice, "installed", lambda server: server.name not in ("neocmakelsp", "tombi"))


def _project(root, *names):
    for name in names:
        (root / name).write_text("project(p)\n" if name == "CMakeLists.txt" else "")
    Trust().trust(root)
    return root


def _offered(window, app):
    """The keys of the offers, once the window looked at its files."""
    window._post(lambda: window._offers.withdraw("welcome"))
    app.wait_until(lambda: window._server_offer._looked, 20)
    return lambda: [key for key in window._offers._waiting if key.startswith("server.")]


def test_both_build_systems_have_their_server_offered_but_meson(tmp_path, nothing_installed):
    window = build_window(open_workspace(_project(tmp_path, "meson.build", "CMakeLists.txt", "Cargo.toml")))
    try:
        with prism.headless(window, timeout=60) as app:
            offered = _offered(window, app)
            app.wait_until(lambda: sorted(offered()) == ["server.cmake", "server.toml"], 20)
            texts = {offer.text for offer in window._offers._waiting.values()}
            assert CMAKE in texts and "Install tombi for TOML completion" in texts
    finally:
        window.close()


def test_a_refused_offer_stays_refused_in_that_project(tmp_path, nothing_installed):
    root = _project(tmp_path, "meson.build", "CMakeLists.txt")
    window = build_window(open_workspace(root))
    try:
        with prism.headless(window, timeout=60) as app:
            offered = _offered(window, app)
            app.wait_until(lambda: offered() == ["server.cmake"], 20)
            window._post(lambda: [window._offers.withdraw(key) for key in list(window._offers._waiting) if key != "server.cmake"])
            app.wait_until(lambda: window.of_text.value == CMAKE, 10)
            window.of_no.value += 1
            app.wait_until(lambda: not offered(), 10)
    finally:
        window.close()
    again = build_window(open_workspace(root))
    try:
        with prism.headless(again, timeout=60) as app:
            offered = _offered(again, app)
            app.wait_until(lambda: "server.cmake" in again._offers._refused, 20)
            assert offered() == []
    finally:
        again.close()


def test_meson_alone_is_offered_nothing(tmp_path, nothing_installed):
    window = build_window(open_workspace(_project(tmp_path, "meson.build")))
    try:
        with prism.headless(window, timeout=60) as app:
            offered = _offered(window, app)
            looked = []
            window._post(lambda: looked.append(window._server_offer.files_changed()))
            app.wait_until(lambda: looked, 5)
            assert offered() == [] and "meson" in window._server_offer._looked
    finally:
        window.close()


def test_an_offer_made_later_comes_before_the_server_of_a_build_file(tmp_path, nothing_installed):
    """An environment to make, a tool to install, matter more than completion in a build file."""
    window = build_window(open_workspace(_project(tmp_path, "CMakeLists.txt")))
    try:
        with prism.headless(window, timeout=60) as app:
            offered = _offered(window, app)
            app.wait_until(lambda: offered() == ["server.cmake"], 20)
            window._post(lambda: [window._offers.withdraw(key) for key in list(window._offers._waiting) if key != "server.cmake"])
            app.wait_until(lambda: window.of_text.value == CMAKE, 10)
            window._post(lambda: window._offers.make(Offer("later", "Make the environment", "Make", lambda: None)))
            app.wait_until(lambda: window.of_text.value == "Make the environment", 10)
    finally:
        window.close()


def test_a_project_that_counts_cmake_as_code_is_offered_its_server_for_files_of_any_folder(tmp_path, nothing_installed):
    root = _project(tmp_path, "meson.build")
    for folder in (".candide", "cmake"):
        (root / folder).mkdir()
    (root / ".candide" / "settings.toml").write_text('[languages]\ncmake = "primary"\n')
    (root / "cmake" / "options.cmake").write_text("option(A)\n")
    window = build_window(open_workspace(root))
    try:
        with prism.headless(window, timeout=60) as app:
            offered = _offered(window, app)
            app.wait_until(lambda: offered() == ["server.cmake"], 20)
    finally:
        window.close()
