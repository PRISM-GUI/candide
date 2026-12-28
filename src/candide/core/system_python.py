"""The Python of the system, and the modules that come with its packages rather than from PyPI: `rpm`, `gi`, `dnf`,
`selinux`, `libvirt`, `systemd`… On Fedora, Debian and Arch. A project's `.venv` sees them only if it is made to."""

from __future__ import annotations

import pathlib
import re
import sys
from collections.abc import Iterable

from candide.core.setup import INSTALLS

PYTHON = pathlib.Path("/usr/bin/python3")
_NAME = re.compile(r"[A-Za-z_]\w*", re.ASCII)  # what a program printed: never a path, nor a pattern
_VERSION = re.compile(r"python(\d+)\.(\d+)")
# Where Fedora, Arch and Debian keep what their packages install, X being the version of the Python the link leads to.
_FOLDERS = ("/usr/lib64/python{}/site-packages", "/usr/lib/python{}/site-packages", "/usr/lib/python3/dist-packages")
# The package of the system that brings each module, as Fedora names it and as Debian does; Arch has none of them.
_PACKAGES = {
    "rpm": ("python3-rpm", "python3-rpm"),
    "gi": ("python3-gobject", "python3-gi"),
    "dnf": ("python3-dnf", "python3-dnf"),
    "gpg": ("python3-gpg", "python3-gpg"),
    "libvirt": ("python3-libvirt", "python3-libvirt"),
    "selinux": ("python3-libselinux", "python3-selinux"),
    "semanage": ("python3-libsemanage", "python3-semanage"),
    "dbus": ("python3-dbus", "python3-dbus"),
    "libdnf5": ("python3-libdnf5", "python3-libdnf5"),
    "systemd": ("python3-systemd", "python3-systemd"),
    "hawkey": ("python3-hawkey", "python3-hawkey"),
    "solv": ("python3-solv", "python3-solv"),
    "librepo": ("python3-librepo", "python3-librepo"),
    "createrepo_c": ("python3-createrepo_c", "python3-createrepo-c"),
    "nftables": ("python3-nftables", "python3-nftables"),
    "firewall": ("python3-firewall", "python3-firewall"),
    "guestfs": ("python3-libguestfs", "python3-guestfs"),
    "samba": ("python3-samba", "python3-samba"),
    "ipalib": ("python3-ipalib", "python3-ipalib"),
    "ipapython": ("python3-ipalib", "python3-ipalib"),
    "ipaclient": ("python3-ipaclient", None),
    "ipaserver": ("python3-ipaserver", None),
    "blivet": ("python3-blivet", None),
    "koji": ("python3-koji", None),
    "seobject": ("python3-policycoreutils", None),
    "setools": ("python3-setools", "python3-setools"),
    "audit": ("python3-audit", "python3-audit"),
    "pykickstart": ("python3-kickstart", None),
    "SSSDConfig": ("python3-sssdconfig", "python3-sss"),
    "apt": (None, "python3-apt"),
}
_COLUMN = {"dnf": 0, "apt": 1}  # what the table says for each manager; others install no such package


def version(python: pathlib.Path = PYTHON) -> str:
    """What the name of the file `python`, a link, leads to says ("3.14"); "" when there is none, when it is not so
    named, or when this is no Linux."""
    if sys.platform != "linux":
        return ""
    try:
        leads = python.resolve(strict=True)
    except (OSError, RuntimeError):
        return ""
    found = _VERSION.fullmatch(leads.name)
    return f"{found[1]}.{found[2]}" if found else ""


def those_there(modules: Iterable[str], folders: Iterable[pathlib.Path] | None = None) -> tuple[str, ...]:
    """Those of `modules` that the folders have, in the order given, once each: the first part of a dotted name, as
    `gi.repository` is `gi`. `folders`: those of the system's Python by default."""
    places = tuple(folders) if folders is not None else _system_folders()
    names = (module.partition(".")[0] for module in modules)
    return tuple(name for name in dict.fromkeys(names) if _NAME.fullmatch(name) and _in(places, name))


def command_for(modules: Iterable[str], manager: str | None) -> str | None:
    """The command that installs the packages of the system that bring those of `modules` the table knows: packages
    once each, in the order given; None when it knows none of them, or none for this manager."""
    column = _COLUMN.get(manager or "")
    if column is None:
        return None
    packages = dict.fromkeys(package for module in modules if (package := _package(module, column)))
    return INSTALLS[manager].format(" ".join(packages)) if packages else None


def _system_folders() -> tuple[pathlib.Path, ...]:
    found = version()
    return tuple(pathlib.Path(folder.format(found)) for folder in _FOLDERS) if found else ()


def _in(folders: Iterable[pathlib.Path], name: str) -> bool:
    """Whether one of the folders has this module: a package, a file of its own, or what a compiled module is."""
    for folder in folders:
        if (folder / name / "__init__.py").is_file() or (folder / f"{name}.py").is_file() or (folder / f"{name}.so").is_file():
            return True
        if any(folder.glob(f"{name}.*.so")):
            return True
    return False


def _package(module: str, column: int) -> str:
    """The package of the system that brings this module; "" when the table knows none of that name, or none for this manager."""
    known = _PACKAGES.get(module)
    return known[column] if known and known[column] else ""
