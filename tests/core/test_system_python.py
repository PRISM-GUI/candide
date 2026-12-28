"""The Python of the system, which has the modules that come with packages of the system rather than from PyPI."""

import sys
from types import SimpleNamespace

import pytest

from candide.core import system_python


def _on(monkeypatch, platform: str) -> None:
    """The module asks the platform which one it is: it is told."""
    monkeypatch.setattr(system_python, "sys", SimpleNamespace(platform=platform))


@pytest.mark.skipif(sys.platform == "win32", reason="a link stands for the Python of the system")
def test_the_version_is_the_one_the_link_leads_to(tmp_path, monkeypatch):
    _on(monkeypatch, "linux")
    (tmp_path / "python3.14").touch()
    python = tmp_path / "python3"
    python.symlink_to(tmp_path / "python3.14")
    assert system_python.version(python) == "3.14"
    (tmp_path / "python3.9-config").touch()
    other = tmp_path / "python3.9"
    other.symlink_to(tmp_path / "python3.9-config")
    assert system_python.version(other) == ""  # not so named
    assert system_python.version(tmp_path / "nowhere") == ""


@pytest.mark.skipif(sys.platform == "win32", reason="a link stands for the Python of the system")
def test_only_a_linux_says_which_python_its_system_has(tmp_path, monkeypatch):
    _on(monkeypatch, "linux")
    (tmp_path / "python3.12").touch()
    python = tmp_path / "python3"
    python.symlink_to(tmp_path / "python3.12")
    assert system_python.version(python) == "3.12"
    _on(monkeypatch, "darwin")
    assert system_python.version(python) == ""


def test_the_modules_the_folders_have_in_the_order_asked(tmp_path):
    fedora, debian = tmp_path / "lib64", tmp_path / "dist"
    for folder in (fedora, debian):
        folder.mkdir()
    (fedora / "rpm").mkdir()
    (fedora / "rpm" / "__init__.py").touch()
    (debian / "gi").mkdir()
    (debian / "gi" / "__init__.py").touch()
    (debian / "selinux.py").touch()
    (debian / "libvirt.cpython-314-x86_64-linux-gnu.so").touch()
    (debian / "systemd.so").touch()
    (debian / "empty").mkdir()  # a folder with no __init__.py is nobody's module
    asked = ("rpm", "gi.repository", "selinux", "libvirt", "systemd", "empty", "nope", "rpm")
    assert system_python.those_there(asked, (fedora, debian)) == ("rpm", "gi", "selinux", "libvirt", "systemd")


def test_a_name_that_is_no_module_is_never_taken_for_a_path(tmp_path):
    folder = tmp_path / "site-packages"
    folder.mkdir()
    (folder / "numpy.py").touch()
    assert system_python.those_there(("numpy", "../numpy", "nu-mpy", "num py", "", "..", "numpy*"), (folder,)) == ("numpy",)


@pytest.mark.parametrize(("modules", "manager", "command"), [
    (("rpm",), "dnf", "sudo dnf install python3-rpm"),
    (("rpm", "gi"), "dnf", "sudo dnf install python3-rpm python3-gobject"),
    (("gi", "rpm"), "apt", "sudo apt install python3-gi python3-rpm"),
    (("ipalib", "ipapython"), "dnf", "sudo dnf install python3-ipalib"),  # one package for the two
    (("selinux", "SSSDConfig"), "apt", "sudo apt install python3-selinux python3-sss"),
    (("ipaclient", "koji", "pykickstart"), "apt", None),  # of Fedora only
    (("apt",), "dnf", None),
    (("nowhere_at_all",), "dnf", None),
    (("rpm",), None, None),
    (("rpm",), "pacman", None),
    (("rpm",), "brew", None),
])
def test_the_command_that_installs_the_packages_of_the_system(modules, manager, command):
    assert system_python.command_for(modules, manager) == command


def test_the_command_names_each_package_once_in_the_order_asked():
    assert system_python.command_for(("gi", "rpm", "gi.repository", "rpm"), "apt") == "sudo apt install python3-gi python3-rpm"
