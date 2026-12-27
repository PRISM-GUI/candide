"""Finding ESP-IDF, and what its commands need. Its program is a fake one."""

import json
import os
import pathlib
import shutil
import sys

import pytest

from candide.plugins import esp_idf
from candide.plugins.esp_idf import IdfError, environment, find
from conftest import write_program

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake Python environment is a script")

EXPORT = """
import json, os, pathlib, sys
here = pathlib.Path(__file__).parent
(here / "asked").write_text(json.dumps([sys.argv[1:], os.environ["IDF_PATH"], os.environ["IDF_TOOLS_PATH"]]))
pathlib.Path(os.environ["IDF_DEACTIVATE_FILE_PATH"]).write_text("{}")
if (here / "broken").exists():
    sys.exit("ERROR: tool xtensa-esp-elf has no installed versions. Please run install\\nmore")
print("a line that says something")
print("OPENOCD_SCRIPTS=/tools/scripts")
print("PATH=/tools/xtensa/bin:/tools/riscv/bin:$PATH")
print("IDF_DEACTIVATE_FILE_PATH=" + os.environ["IDF_DEACTIVATE_FILE_PATH"])
"""


def make_idf(folder, version="6.3"):
    major, minor = version.split(".")
    (folder / "tools" / "cmake").mkdir(parents=True)
    (folder / "tools" / "idf_tools.py").write_text(EXPORT)
    (folder / "tools" / "cmake" / "version.cmake").write_text(f"set(IDF_VERSION_MAJOR {major})\nset(IDF_VERSION_MINOR {minor})\nset(IDF_VERSION_PATCH 0)\n")
    return folder


def make_python(tools, name="idf6.3_py3.14_env", code=f"import os, sys\nos.execv({sys.executable!r}, [{sys.executable!r}, *sys.argv[1:]])"):
    folder = tools / "python_env" / name / "bin"
    folder.mkdir(parents=True)
    write_program(folder, "python", code)
    return folder.parent


@pytest.fixture
def home(tmp_path):
    made = tmp_path / "home"
    made.mkdir()
    return made


def _find(home, **said):
    return find(said, home, home / ".espressif/tools/eim_idf.json")


def test_none_is_none(home):
    assert _find(home) is None and _find(home, IDF_PATH=str(home / "nowhere")) is None


def test_the_one_of_the_environment_comes_first(home):
    make_idf(home / "esp" / "esp-idf")
    named = make_idf(home / "mine")
    env = make_python(home / "tools")
    found = _find(home, IDF_PATH=str(named), IDF_TOOLS_PATH=str(home / "tools"))
    assert (found.path, found.tools, found.python_env) == (named, home / "tools", env)
    assert _find(home, IDF_PATH=str(named), IDF_PYTHON_ENV_PATH="/active").python_env == pathlib.Path("/active")


def test_the_usual_folder_with_the_python_of_its_version(home):
    idf = make_idf(home / "esp" / "esp-idf")
    make_python(home / ".espressif", "idf5.5_py3.12_env")
    env = make_python(home / ".espressif")
    assert _find(home) == esp_idf.Install(idf, home / ".espressif", env)


def test_the_installers_choice_and_not_an_install_that_did_not_end(home):
    old, chosen = make_idf(home / "v5"), make_idf(home / "v6")
    tools = home / ".espressif" / "tools"
    tools.mkdir(parents=True)
    whole = {"idfToolsPath": str(tools), "python": str(tools / "python/v6/venv/bin/python"), "activationScript": str(tools / "activate.sh")}
    known = [{"id": "cut", "path": str(home / "v7"), "idfToolsPath": str(tools)}, {"id": "a", "path": str(old), **whole}, {"id": "b", "path": str(chosen), **whole}]
    (tools / "eim_idf.json").write_text(json.dumps({"idfInstalled": known, "idfSelectedId": "b"}))
    found = _find(home)
    assert found == esp_idf.Install(chosen, tools, tools / "python/v6/venv", tools / "activate.sh")
    (tools / "activate.sh").write_text('[ "$1" = -e ] && printf "PATH=/tools/cmake/bin\\nSYSTEM_PATH=$PATH\\nIDF_VERSION=6.0.0\\n"')
    said = environment(found, "/usr/bin")
    assert said["PATH"] == os.pathsep.join([str(tools / "python/v6/venv/bin"), "/tools/cmake/bin", "/usr/bin"])
    assert (said["IDF_VERSION"], said["IDF_PATH"]) == ("6.0.0", str(chosen)) and "SYSTEM_PATH" not in said
    (tools / "eim_idf.json").write_text("[]")
    assert _find(home) is None


def test_its_environment_goes_over_the_path_there_is(home):
    idf, env = make_idf(home / "esp" / "esp-idf"), make_python(home / ".espressif")
    said = environment(_find(home), "/usr/bin")
    assert said["PATH"] == os.pathsep.join([str(env / "bin"), "/tools/xtensa/bin", "/tools/riscv/bin", "/usr/bin"])
    assert (said["IDF_PATH"], said["OPENOCD_SCRIPTS"], said["IDF_PYTHON_ENV_PATH"]) == (str(idf), "/tools/scripts", str(env))
    assert "IDF_DEACTIVATE_FILE_PATH" not in said and esp_idf.python(said) == str(env / "bin" / "python")
    asked = json.loads((idf / "tools" / "asked").read_text())
    assert asked == [["export", "--format", "key-value"], str(idf), str(home / ".espressif")]


def test_one_that_is_not_whole_says_what_it_says_itself(home):
    idf = make_idf(home / "esp" / "esp-idf")
    with pytest.raises(IdfError, match="was not installed to the end: run its install.sh"):
        environment(_find(home), "")
    make_python(home / ".espressif")
    (idf / "tools" / "broken").touch()
    with pytest.raises(IdfError, match="is not whole: ERROR: tool xtensa-esp-elf has no installed versions. Please run install$"):
        environment(_find(home), "")


def test_the_compiler_of_a_chip(tmp_path):
    for name in ("xtensa-esp32s3-elf-gcc", "riscv32-esp-elf-gcc"):
        write_program(tmp_path, name, "")
    path = str(tmp_path)
    assert esp_idf.compiler("esp32c3", path) == esp_idf.compiler("esp32s31", path) == shutil.which("riscv32-esp-elf-gcc", path=path)
    assert esp_idf.compiler("esp32s3", path) == shutil.which("xtensa-esp32s3-elf-gcc", path=path)
    assert esp_idf.compiler("esp32", path) is None


def test_its_own_clangd_is_the_newest_there(home):
    idf = make_idf(home / "esp" / "esp-idf")
    assert esp_idf.clangd(None) is None and esp_idf.clangd(_find(home)) is None
    for at, version in enumerate(("esp-20", "esp-22")):
        folder = home / ".espressif/tools/esp-clangd" / version / "esp-clangd/bin"
        folder.mkdir(parents=True)
        os.utime(write_program(folder, "clangd", ""), (at + 1, at + 1))
    assert "esp-22" in esp_idf.clangd(_find(home)) and idf.exists()


@pytest.mark.parametrize(("compiler", "ours"), [
    ("/t/riscv32-esp-elf-g++", True), ("xtensa-esp32s3-elf-gcc", True), ("xtensa-esp-elf-gcc", True), ("riscv32-unknown-elf-gcc", False), ("/usr/bin/gcc", False),
])
def test_the_compilers_for_its_chips(compiler, ours):
    assert esp_idf.makes_for_its_chips(compiler) is ours


@pytest.mark.parametrize("compiler, target, chip", [
    ("xtensa-esp32s3-elf-gcc", "esp32", "esp32s3"), ("/opt/xtensa-esp32-elf-g++", "esp32c3", "esp32"),
    ("riscv32-esp-elf-gcc", "esp32c6", "esp32c6"), ("riscv32-esp-elf-gcc", "esp32", "all"),
])
def test_the_chip_a_missing_compiler_is_installed_for(compiler, target, chip):
    assert esp_idf.chip_of(compiler, target) == chip
