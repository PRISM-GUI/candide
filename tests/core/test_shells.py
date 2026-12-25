"""The shell of a terminal: the user's choice, then the system's own."""

import pathlib

import pytest

from candide.core import programs, shells

PROJECT = pathlib.Path("/project")


@pytest.fixture
def there(monkeypatch):
    """The programs of this machine; `find` is told which folder's not to take."""
    asked = []

    def use(**found):
        monkeypatch.setattr(programs, "find", lambda name, *, outside: asked.append(outside) or found.get(name))
        return asked

    return use


def test_windows_has_powershell_7_first_then_its_own_then_cmd(there):
    there(pwsh=r"C:\PS\pwsh.EXE", powershell=r"C:\W\powershell.EXE", cmd=r"C:\W\cmd.EXE")
    assert shells.command("", PROJECT, "win32", {}) == [r"C:\PS\pwsh.EXE", "-NoLogo"]
    there(powershell=r"C:\W\powershell.EXE", cmd=r"C:\W\cmd.EXE")
    assert shells.command("", PROJECT, "win32", {}) == [r"C:\W\powershell.EXE", "-NoLogo"]
    there(cmd=r"C:\W\cmd.EXE")
    assert shells.command("", PROJECT, "win32", {}) == [r"C:\W\cmd.EXE"]
    there()
    assert shells.command("", PROJECT, "win32", {"SystemRoot": r"D:\Win"}) == [r"D:\Win\System32\cmd.exe"]


def test_elsewhere_it_is_the_users_login_shell(there):
    there()
    assert shells.command("", PROJECT, "linux", {"SHELL": "/bin/zsh"}) == ["/bin/zsh"]
    assert shells.command("", PROJECT, "linux", {}) == ["/bin/sh"]
    assert shells.command("", PROJECT, "darwin", {"SHELL": "/bin/zsh"}) == ["/bin/zsh", "-l"]


def test_the_one_chosen_comes_first_while_it_is_there(there):
    there(fish="/usr/bin/fish", cmd=r"C:\W\cmd.EXE", pwsh=r"C:\PS\pwsh.EXE")
    assert shells.command("fish", PROJECT, "linux", {"SHELL": "/bin/zsh"}) == ["/usr/bin/fish"]
    assert shells.command("cmd", PROJECT, "win32", {}) == [r"C:\W\cmd.EXE"]
    assert shells.command("gone", PROJECT, "linux", {"SHELL": "/bin/zsh"}) == ["/bin/zsh"]


def test_a_program_of_the_project_is_never_the_shell(tmp_path, monkeypatch):
    for name in ("pwsh", "fish"):
        (tmp_path / name).write_text("#!/bin/sh\n")
        (tmp_path / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    assert shells.command("fish", tmp_path, "linux", {"SHELL": "/bin/zsh"}) == ["/bin/zsh"]
    assert shells.command("", tmp_path, "win32", {}) == ["C:\\Windows\\System32\\cmd.exe"]
    assert shells.installed(tmp_path) == []


def test_those_to_choose_from_are_the_ones_installed(there):
    asked = there(pwsh="x", cmd="x", bash="x", fish="x")
    assert shells.installed(PROJECT, "win32") == ["pwsh", "cmd"]
    assert shells.installed(PROJECT, "linux") == ["bash", "fish", "pwsh"]
    assert all(outside == [PROJECT] for outside in asked)


def test_a_tab_has_the_shells_name():
    assert shells.name_of(r"C:\PS\pwsh.EXE") == "pwsh"
    assert shells.name_of("/usr/bin/zsh") == "zsh"
    assert shells.name_of("cmd") == "cmd"
