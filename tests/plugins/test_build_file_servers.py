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
    def __init__(self, root, files, window=object()):
        self.settled = threading.Event()
        self.settled.set()
        self.window = window
        self.workspace = type("W", (), {"root": root, "files": lambda _self: files})()
        from candide.core.languages import Languages

        self.languages = Languages.load_builtin()


@pytest.fixture
def rig(tmp_path, monkeypatch):
    trusted = {tmp_path}
    monkeypatch.setattr(more_languages, "Trust", lambda: type("T", (), {"trusts": lambda _self, root: root in trusted})())
    monkeypatch.setattr(more_languages.server_choice, "installed", lambda server: server.name != "tombi")
    served = {name: _Provider() for name in ("cmake", "meson", "toml", "json")}

    def start(files, **how):
        more_languages._start_build_servers(_Core(tmp_path, files, **how), served, threading.Event())
        return {name: provider.woken for name, provider in served.items() if provider.woken}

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
