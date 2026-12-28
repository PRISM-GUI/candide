"""ESP-IDF, Espressif's own tools for its chips: where it is installed, and what its commands need in their environment.
Nothing of it is Candide's: the user installs it."""

from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass

PAGE = "https://docs.espressif.com/projects/esp-idf/en/stable/esp32/get-started/"
_TOOL = "tools/idf_tools.py"
_SECONDS = 60
_USUAL = ("esp/esp-idf", "esp/*/esp-idf", ".espressif/*/esp-idf")  # in the home folder
_SUFFIX = ".exe" if os.name == "nt" else ""
_COMPILERS = re.compile(r"(?:riscv32-esp|xtensa-esp\w*)-elf-")
_XTENSA = ("esp32", "esp32s2", "esp32s3")
_FOR_ONE_CHIP = re.compile(r"xtensa-(esp\w+)-elf-")
_VERSION = re.compile(r"IDF_VERSION_(?:MAJOR|MINOR)\s+(\d+)")
_TOOLS, _PYTHON_ENV, _MADE_FILE = "IDF_TOOLS_PATH", "IDF_PYTHON_ENV_PATH", "IDF_DEACTIVATE_FILE_PATH"
_INSTALL = "install.bat" if os.name == "nt" else "install.sh"
_SCRIPTS, _PYTHON = ("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")


class IdfError(ValueError):
    """ESP-IDF is not there, or not whole; the message says why."""


@dataclass(frozen=True)
class Install:
    path: pathlib.Path
    tools: pathlib.Path  # its compilers
    python_env: pathlib.Path | None  # the Python environment made for it
    script: pathlib.Path | None = None  # Espressif's installer's, which says the rest


def installer_file() -> pathlib.Path:
    """Where Espressif's installer (eim) writes what it installed."""
    folder = pathlib.Path("C:/Espressif/tools") if os.name == "nt" else pathlib.Path.home() / ".espressif/tools"
    return folder / "eim_idf.json"


def find(environment: Mapping[str, str] = os.environ, home: pathlib.Path | None = None, installer: pathlib.Path | None = None) -> Install | None:
    """The one of the environment, else the one chosen in Espressif's installer, else where it usually goes."""
    folder, said = home or pathlib.Path.home(), environment.get("IDF_PATH")
    if said and _is_there(pathlib.Path(said)):
        return _by_script(pathlib.Path(said), environment, folder)
    by_installer = next((install for install in _installed(installer or installer_file()) if _is_there(install.path)), None)
    usual = (path for place in _USUAL for path in sorted(folder.glob(place), reverse=True) if _is_there(path))
    return by_installer or next((_by_script(path, {}, folder) for path in usual), None)


def _is_there(path: pathlib.Path) -> bool:
    return (path / _TOOL).is_file()


def _installed(file: pathlib.Path) -> list[Install]:
    """The one the user chose first; an install that did not end says less, and is left out."""
    try:
        said = json.loads(file.read_text(encoding="utf-8"))
        known = sorted(said["idfInstalled"], key=lambda each: each["id"] != said.get("idfSelectedId"))
        return [
            Install(
                pathlib.Path(each["path"]), pathlib.Path(each["idfToolsPath"]), pathlib.Path(each["python"]).parent.parent,
                pathlib.Path(each["activationScript"]),
            )
            for each in known
            if "python" in each and "activationScript" in each
        ]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _by_script(path: pathlib.Path, environment: Mapping[str, str], home: pathlib.Path) -> Install:
    """One installed with its own install.sh, which keeps a Python environment for each of its versions."""
    tools = pathlib.Path(environment.get(_TOOLS) or home / ".espressif")
    if said := environment.get(_PYTHON_ENV):
        return Install(path, tools, pathlib.Path(said))
    try:
        version = ".".join(_VERSION.findall((path / "tools/cmake/version.cmake").read_text(encoding="utf-8")))
    except OSError:
        version = ""
    made = [folder for folder in tools.glob(f"python_env/idf{version}_py*_env") if (folder / _SCRIPTS / _PYTHON).exists()]
    return Install(path, tools, max(made, key=lambda folder: folder.stat().st_mtime, default=None))


def environment(install: Install, path: str) -> dict[str, str]:
    """What its commands need, over `path`, the PATH there is. Runs ESP-IDF's own program, for up to a minute."""
    if install.python_env is None:
        raise IdfError(f"ESP-IDF in {install.path} was not installed to the end: run its {_INSTALL}")
    said = _variables(_export(install))
    # A shell would put its own PATH at the end of the line.
    folders = [folder for folder in said.pop("PATH", "").split(os.pathsep) if folder and folder not in ("$PATH", "%PATH%")]
    for of_a_shell in (_MADE_FILE, "SYSTEM_PATH"):
        said.pop(of_a_shell, None)
    return {**_known(install), **said, "PATH": os.pathsep.join([str(install.python_env / _SCRIPTS), *folders, path])}


def _known(install: Install) -> dict[str, str]:
    return {"IDF_PATH": str(install.path), _TOOLS: str(install.tools), _PYTHON_ENV: str(install.python_env)}


def _question(install: Install) -> list[str]:
    """ESP-IDF's own tool refuses to answer when its installer was told of some chips only: there, the installer's script does.
    On Windows that script is for PowerShell, and ESP-IDF's tool is asked."""
    if install.script is not None and os.name != "nt":
        return ["/bin/sh", str(install.script), "-e"]
    return [str(install.python_env / _SCRIPTS / _PYTHON), str(install.path / _TOOL), "export", "--format", "key-value"]


def _export(install: Install) -> str:
    argv = _question(install)
    with tempfile.TemporaryDirectory() as folder:  # it leaves a file there, for a shell to come back from it
        known = {**_known(install), _MADE_FILE: str(pathlib.Path(folder) / "made")}
        try:
            done = subprocess.run(argv, env={**os.environ, **known}, stdin=subprocess.DEVNULL, capture_output=True, timeout=_SECONDS)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise IdfError(f"ESP-IDF in {install.path} does not answer: {error}") from error
    if done.returncode != 0:
        said = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise IdfError(f"ESP-IDF in {install.path} is not whole: {said[0] if said else f'exit code {done.returncode}'}")
    return done.stdout.decode("utf-8", "replace")


def _variables(text: str) -> dict[str, str]:
    pairs = [line.split("=", 1) for line in text.splitlines() if "=" in line]
    return {name.strip(): value.strip() for name, value in pairs if name.strip().isidentifier()}


def compiler(chip: str, path: str) -> str | None:
    """A chip's own, on `path`: ESP-IDF may be installed for other chips only."""
    names = (f"xtensa-{chip}-elf-gcc", *(() if chip in _XTENSA else ("riscv32-esp-elf-gcc",)))
    return next(filter(None, (shutil.which(name, path=path) for name in names)), None)


def makes_for_its_chips(compiler: str) -> bool:
    return _COMPILERS.match(pathlib.PurePath(compiler).name) is not None


def clangd(install: Install | None) -> str | None:
    """Espressif's own, which ESP-IDF brings: another knows neither the names of the newest chips, nor the processor of the first ones, and reads no file for them."""
    places = (install.tools, install.tools / "tools") if install is not None else ()
    found = [file for place in places for file in place.glob(f"esp-clangd/*/esp-clangd/bin/clangd{_SUFFIX}")]
    return str(max(found, key=lambda file: file.stat().st_mtime)) if found else None


def chip_of(compiler: str, target: str) -> str:
    """The chip to install a compiler for, "all" when it is not known. `target`: that of the project."""
    said = _FOR_ONE_CHIP.match(pathlib.PurePath(compiler).name)
    return said[1] if said else "all" if target in _XTENSA else target


def add_chip(install: Install, chip: str) -> str:
    """The command that installs a chip's compiler."""
    return f'"{install.path / _INSTALL}" {chip}'


def python(environment: Mapping[str, str]) -> str:
    return str(pathlib.Path(environment[_PYTHON_ENV]) / _SCRIPTS / _PYTHON)
