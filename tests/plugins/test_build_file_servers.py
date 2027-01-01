"""The servers of a project's build files start with it: each build system's, in a folder the user trusts, with a window."""

import threading

import pytest

from candide.core import build_system
from candide.plugins import more_languages


def test_each_build_file_is_known_by_its_language():
    files = {"meson.build", "CMakeLists.txt", "pyproject.toml", "src/package.json"}
    assert build_system.build_file_languages(files) == {"cmake": "CMakeLists.txt", "meson": "meson.build"}  # pyproject.toml is no build system's
    assert build_system.build_file_languages({"Cargo.toml", "package.json"}) == {"toml": "Cargo.toml", "json": "package.json"}


class _Provider:
    def __init__(self):
        self.woken = []

    def wake(self, path=None):
        self.woken.append(path)


class _Core:
    def __init__(self, root, files, window=object(), primary=()):
        self.settled = threading.Event()
        self.settled.set()
        self.window = window
        self.workspace = type("W", (), {"root": root, "files": lambda _self: files})()
        self.own_files = self.workspace.files
        from candide.core.languages import Languages

        self.languages = Languages.load_builtin()
        self.languages.count_as_code(primary)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    trusted = {tmp_path}
    monkeypatch.setattr(more_languages, "Trust", lambda: type("T", (), {"trusts": lambda _self, root: root in trusted})())
    monkeypatch.setattr(more_languages.server_choice, "installed", lambda server: server.name != "tombi")
    served = {name: _Provider() for name in ("cmake", "meson", "toml", "json")}

    def start(files, **how):
        for provider in served.values():
            provider.woken.clear()
        more_languages._start_build_servers(_Core(tmp_path, files, **how), served, threading.Event())
        return {name: provider.woken.copy() for name, provider in served.items() if provider.woken}

    return start, trusted


def test_each_build_system_starts_its_server(rig):
    start, _trusted = rig
    assert start(["meson.build", "CMakeLists.txt", "package.json", "Cargo.toml"]) == {
        "cmake": ["CMakeLists.txt"], "json": ["package.json"],  # Meson has none; tombi is not installed
    }


def test_nothing_starts_in_a_folder_not_trusted_nor_without_a_window(rig):
    start, trusted = rig
    assert start(["CMakeLists.txt"], window=None) == {}
    trusted.clear()
    assert start(["CMakeLists.txt"]) == {}


def test_a_build_file_of_another_folder_starts_its_server_when_the_project_counts_it_as_code(rig):
    start, _trusted = rig
    files = ["meson.build", "cmake/z.cmake", "cmake/a.cmake", "deep/er/CMakeLists.txt"]
    assert start(files) == {}
    assert start(files, primary={"cmake": "primary"}) == {"cmake": ["cmake/a.cmake"]}
    assert start(["CMakeLists.txt", "a/b.cmake"], primary={"cmake": "primary"}) == {"cmake": ["CMakeLists.txt"]}


def test_what_counts_as_code_is_no_longer_beside_it():
    from candide.core.languages import Languages

    languages = Languages.load_builtin()
    assert languages.code_for_path("CMakeLists.txt") is None
    languages.count_as_code({"cmake": "primary", "python": "primary", "nosuch": "primary"})
    assert languages.primary == ("cmake",) and languages.code_for_path("CMakeLists.txt").name == "cmake"
    assert languages.code_for_path("meson.build") is None
