import os
import shutil
import sys
import threading
import time

import pytest

from conftest import write_program

from candide.core.core import open_workspace
from candide.core.python_env import version_of
from candide.core.trust import Trust
from candide.plugins import python_envs
from candide.plugins.meson_jobs import Finished
from candide.plugins.python_envs import _reason, environment_of


@pytest.mark.parametrize(
    "lines, reason",
    [
        (["  × Failed to build `speasy @ file:///x`", "      raise type(e)(message) from None",
          "      \x1b[1;35mRuntimeError\x1b[0m: Error getting the version", "", "hint: Build failures usually indicate"],
         "RuntimeError: Error getting the version"),
        (["ERROR: Could not find a version", "ERROR: No matching distribution found for nope", "[notice] A new release of pip"],
         "ERROR: No matching distribution found for nope"),
        (["cannot run uv: No such file or directory"], "cannot run uv: No such file or directory"),
        ([], "it failed"),
    ],
)
def test_the_reason_is_the_error_and_not_the_last_line(lines, reason):
    assert _reason(Finished(1, False, 0.0, tuple(lines))) == reason


@pytest.fixture
def envs(tmp_path, monkeypatch):
    """A project with an environment; `envs.commands_are(...)` says what making it again runs."""
    (tmp_path / "requirements.txt").touch()
    (tmp_path / ".venv" / "bin").mkdir(parents=True)
    (tmp_path / ".venv" / "bin" / "python").touch()
    (tmp_path / ".venv" / "pyvenv.cfg").write_text("version = 3.12.0\n")
    Trust().trust(tmp_path)
    core = open_workspace(tmp_path)
    plugin = core.python_envs
    plugin.commands_are = lambda *scripts: monkeypatch.setattr(
        python_envs, "creation", lambda *_a, **_k: [[sys.executable, "-c", script, "--clear"] for script in scripts]
    )
    yield plugin
    core.close()


MAKE = "import pathlib; f = pathlib.Path('.venv/bin'); f.mkdir(parents=True); (f / 'python').touch(); (f.parent / 'pyvenv.cfg').write_text('version = 3.14.0')"


def _versions(root):
    return {folder.name: version_of(folder / "bin" / "python") for folder in root.iterdir() if folder.name.startswith(".venv")}


def test_an_environment_made_again_replaces_the_old_one(envs):
    envs.commands_are(MAKE, "pass")
    assert envs.create() == "Python 3.14.0 in .venv"
    assert envs.current.version == "3.14.0"  # at once: what waited for it goes on
    assert _versions(envs.root) == {".venv": "3.14.0"}


def test_the_old_environment_comes_back_when_the_new_one_fails(envs):
    envs.commands_are(MAKE, "print('ERROR: no such package'); raise SystemExit(1)")
    assert envs.create() == "The environment is not ready: ERROR: no such package. The one from before is still there"
    assert _versions(envs.root) == {".venv": "3.12.0"}
    assert not envs.current.incomplete


@pytest.mark.parametrize("said", [
    ["error: No solution found when resolving dependencies", "  cause: Because tabipy==0.1 has inconsistent metadata, we can conclude that", "         nothing works.", "hint: Metadata"],
    ["  \u00d7 No solution found when resolving dependencies:", "  \u2570\u2500\u25b6 Because tabipy==0.1 has", "      inconsistent metadata, we can conclude that it fails."],
], ids=["new", "old"])
def test_why_the_packages_do_not_go_together_is_said(envs, said):
    envs.commands_are(MAKE, f"print({chr(10).join(said)!r}); raise SystemExit(1)")
    assert "No solution found when resolving dependencies: tabipy==0.1 has inconsistent metadata." in envs.create()


def test_making_one_can_be_stopped(envs):
    envs.commands_are(MAKE, "import pathlib, time; pathlib.Path('begun').touch(); time.sleep(60)")
    answers = []
    thread = threading.Thread(target=lambda: answers.append(envs.create()))
    thread.start()
    deadline = time.monotonic() + 20
    while not (envs.root / "begun").exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    envs.cancel()
    thread.join(15)
    assert answers == ["Stopped. The one from before is still there"]
    assert _versions(envs.root) == {".venv": "3.12.0"}


def test_an_incomplete_environment_is_known_until_something_is_installed(envs):
    shutil.rmtree(envs.root / ".venv")
    envs.commands_are(MAKE, "import pathlib; pathlib.Path('.venv/lib/python3.14/site-packages').mkdir(parents=True); raise SystemExit(1)")
    envs.create()
    assert environment_of(envs.root).incomplete  # read from the folder: also after a restart
    packages = envs.root / ".venv" / "lib" / "python3.14" / "site-packages"
    later = time.time() + 5
    os.utime(packages, (later, later))
    assert not environment_of(envs.root).incomplete


def test_dependencies_that_changed_are_installed_without_making_the_environment_again(envs, monkeypatch):
    packages = ".venv/lib/python3.14/site-packages"
    envs.commands_are(MAKE, f"import pathlib; pathlib.Path('{packages}').mkdir(parents=True)")
    envs.create()
    later = time.time() + 5
    (envs.root / "requirements.txt").write_text("numpy")
    os.utime(envs.root / "requirements.txt", (later, later))
    assert environment_of(envs.root).outdated and envs.environment()["outdated"]
    monkeypatch.setattr(
        python_envs, "creation",
        lambda *_a, **_k: [[sys.executable, "-I", "-m", "venv", "--clear", "nope"], [sys.executable, "-c", "open('installed', 'w')"]],
    )
    assert envs.update() == "The project's dependencies are installed"
    assert (envs.root / "installed").exists() and not (envs.root / "nope").exists()
    assert not environment_of(envs.root).outdated


def test_an_environment_candide_did_not_make_is_left_alone(envs):
    with pytest.raises(ValueError, match="did not make"):
        envs.update()


def test_changing_the_packages_with_nothing_to_run_ends_at_once(envs):
    assert envs.change(lambda python: [], "The packages are not installed") is None


SYSTEM = str(python_envs.system_python.PYTHON)
SEES = "version = 3.12.0\ninclude-system-site-packages = true\n"


def test_the_packages_of_the_system_are_seen_when_it_is_asked(envs, monkeypatch):
    asked = []
    monkeypatch.setattr(python_envs, "creation", lambda _folder, _project, **given: asked.append(given) or [[sys.executable, "-c", MAKE, "--clear"]])
    monkeypatch.setattr(python_envs.system_python, "version", lambda *_a: "3.12")
    assert envs.create(system_packages=True) == "Python 3.14.0 in .venv"
    assert asked[0]["system"] == SYSTEM and asked[0]["version"] == ""
    assert envs.create() == "Python 3.14.0 in .venv"
    assert asked[1]["system"] == ""  # not asked, and what is there does not see them


def test_an_environment_that_sees_the_system_is_made_again_with_it(envs, monkeypatch):
    (envs.root / ".venv" / "pyvenv.cfg").write_text(SEES)
    asked = []
    monkeypatch.setattr(python_envs, "creation", lambda _folder, _project, **given: asked.append(given) or [[sys.executable, "-c", MAKE, "--clear"]])
    monkeypatch.setattr(python_envs.system_python, "version", lambda *_a: "3.12")
    envs.create()
    assert asked[0]["system"] == SYSTEM
    envs.create(version="3.13")
    assert asked[1]["system"] == ""  # a Python of its own is asked for


def test_the_packages_of_the_system_cannot_be_asked_for_where_there_is_no_such_python(envs, monkeypatch):
    monkeypatch.setattr(python_envs.system_python, "version", lambda *_a: "")
    with pytest.raises(ValueError, match="no Python of its own at"):
        envs.create(system_packages=True)


def test_an_environment_that_sees_the_system_is_updated_with_it(envs, monkeypatch):
    envs.commands_are(MAKE)
    envs.create()
    (envs.root / ".venv" / "pyvenv.cfg").write_text(SEES)
    asked = []
    monkeypatch.setattr(python_envs, "creation", lambda _folder, _project, **given: asked.append(given) or [[sys.executable, "-c", "pass"]])
    monkeypatch.setattr(python_envs.system_python, "version", lambda *_a: "3.12")
    assert envs.update() == "The project's dependencies are installed"
    assert asked[0]["keep"] and asked[0]["system"] == SYSTEM


def test_it_is_made_again_when_the_system_has_another_python_since(envs, monkeypatch):
    envs.commands_are(MAKE)
    envs.create()
    (envs.root / ".venv" / "pyvenv.cfg").write_text(SEES)
    asked = []
    monkeypatch.setattr(python_envs, "creation", lambda _folder, _project, **given: asked.append(given) or [[sys.executable, "-c", MAKE, "--clear"]])
    monkeypatch.setattr(python_envs.system_python, "version", lambda *_a: "3.14")
    assert envs.update() == "The project's dependencies are installed" and envs.made
    assert not asked[-1].get("keep") and asked[-1]["system"] == SYSTEM


def test_the_python_of_the_system_that_the_project_refuses_is_not_used(envs, monkeypatch):
    (envs.root / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "1"\nrequires-python = ">=3.12,<3.14"\n')
    (envs.root / ".venv" / "pyvenv.cfg").write_text(SEES)
    asked = []
    monkeypatch.setattr(python_envs, "creation", lambda _folder, _project, **given: asked.append(given) or [[sys.executable, "-c", MAKE, "--clear"]])
    monkeypatch.setattr(python_envs.system_python, "version", lambda *_a: "3.14")
    envs.create()
    assert asked[0]["system"] == ""
    with pytest.raises(ValueError, match="does not allow Python 3.14"):
        envs.create(system_packages=True)
    assert not envs.made


def test_what_an_environment_made_elsewhere_lacks_is_installed_there(envs, monkeypatch):
    packages = envs.root / ".venv" / "lib" / "python3.12" / "site-packages"
    packages.mkdir(parents=True)
    (envs.root / "requirements.txt").write_text("numpy>=2\nscipy\n")
    now = environment_of(envs.root)
    assert now.lacking == ("numpy>=2", "scipy") and now.outdated and envs.environment()["lacking"] == ["numpy>=2", "scipy"]
    asked = []

    def installation(python, *needs, uv):
        asked.append((python.name, needs))
        make = "import pathlib, sys\nfor name in ('numpy-2.1', 'scipy-1'): f = pathlib.Path(sys.argv[1]) / f'{name}.dist-info'; f.mkdir(); (f / 'METADATA').write_text('Name: ' + name.replace('-', chr(10) + 'Version: '))"
        return [sys.executable, "-c", make, str(packages)]

    monkeypatch.setattr(python_envs, "installation", installation)
    assert envs.update() == "The project's dependencies are installed"
    assert asked == [("python", ("numpy>=2", "scipy"))]
    assert not environment_of(envs.root).lacking


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands for uv")
def test_the_environment_of_a_python_project_below_the_opened_folder(tmp_path, monkeypatch):
    below = tmp_path / "crates" / "demo-py"
    below.mkdir(parents=True)
    (tmp_path / "Cargo.toml").touch()
    (below / "pyproject.toml").write_text('[project]\nname = "demo"\n')
    Trust().trust(tmp_path)
    core = open_workspace(tmp_path)
    monkeypatch.setattr(python_envs, "creation", lambda folder, *_a, **_k: [[sys.executable, "-c", MAKE]])
    try:
        assert core.python_envs.current.is_project and core.python_envs.environment()["python"] == ""
        assert core.python_envs.create([]).startswith("Python 3.14.0")
        assert environment_of(tmp_path).python == below / ".venv" / "bin" / "python" and not (tmp_path / ".venv").exists()
        assert not environment_of(tmp_path).outdated and core.python_envs.note_of(below / ".venv") is not None
    finally:
        core.close()


NOT_BUILT = "print('error: Failed to build \\x1b[36m`matplotlib==3.2.2`\\x1b[39m'); print('AttributeError: no'); raise SystemExit(1)"


def test_a_package_too_old_for_this_python_is_said_with_the_one_it_was_made_for(envs, monkeypatch):
    asked = []
    monkeypatch.setattr(python_envs.ready_made, "last_python", lambda *package: asked.append(package) or "3.8")
    envs.commands_are(MAKE, NOT_BUILT)
    assert envs.create() == "The environment is not ready: AttributeError: no (matplotlib 3.2.2 was last made for Python 3.8). The one from before is still there"
    assert asked == [("matplotlib", "3.2.2")] and envs.too_old == ("matplotlib 3.2.2", "3.8")
    envs.commands_are(MAKE, "pass")
    envs.create()
    assert envs.too_old is None
    monkeypatch.setattr(python_envs, "installations", lambda *_a, **_k: [[sys.executable, "-c", NOT_BUILT]])
    with pytest.raises(ValueError, match=r"are not installed: AttributeError: no \(matplotlib 3.2.2 was last made for Python 3.8\)$"):
        envs.install("matplotlib==3.2.2", "numpy")
    assert envs.too_old == ("matplotlib 3.2.2", "3.8")


def test_the_python_that_uv_may_not_get_unasked_is_told_and_got_when_asked(envs):
    hint = "A managed Python download is available for Python 3.14.2, but Python downloads are set to 'manual'"
    envs.commands_are(f'import os, sys; os.environ.get("UV_PYTHON_DOWNLOADS") == "automatic" or sys.exit("hint: {hint}")', MAKE)
    envs.create()
    assert envs.to_fetch == "3.14.2"
    assert envs.create(download_python=True).startswith("Python 3.") and envs.to_fetch == ""


def test_an_old_package_is_built_with_an_older_setuptools(envs, monkeypatch):
    """uv is tried for real by hand: here a program says what it does."""
    pip = write_program(
        envs.folder.parent,
        "uv",
        "import os, pathlib, sys\n"
        "asked = os.environ.get('UV_BUILD_CONSTRAINT')\n"
        "if asked:\n"
        "    sys.stdout.buffer.write(pathlib.Path(asked).read_bytes())\n"
        "    sys.exit(0)\n"
        "print('error: The build backend returned an error')\n"
        "print(\"       ModuleNotFoundError: No module named 'pkg_resources'\")\n"
        "sys.exit(1)\n",
    )
    monkeypatch.setattr(python_envs, "creation", lambda *_a, **_k: [[sys.executable, "-c", MAKE, "--clear"], [str(pip), "pip", "install", "--python", "p", "x"]])
    assert envs.create().startswith("Python 3.")
    said = "\n".join(envs._core.output.last("build")[1])
    assert "once more with setuptools<82" in said and said.count("setuptools<82") == 2


def test_what_an_old_package_uses_to_be_built_is_put_in_first(envs, monkeypatch):
    """As pycocotools: numpy, then Cython."""
    (envs.folder / "requirements.txt").write_text("numpy<3\nold\n")
    asked = envs.folder.parent / "asked"
    pip = write_program(
        envs.folder.parent,
        "uv",
        "import os, pathlib, sys\n"
        f"asked = pathlib.Path({str(asked)!r})\n"
        "words = sys.argv[1:]\n"
        "with asked.open('a', encoding='utf-8', newline='\\n') as log:\n"
        "    log.write(os.environ.get('UV_NO_BUILD_ISOLATION', '') + '|' + ' '.join(words) + chr(10))\n"
        "if 'wheel' in words:\n"
        "    sys.exit(0)\n"
        "print('error: The build backend returned an error')\n"
        "said = asked.read_text(encoding='utf-8')\n"
        "for name in ('numpy', 'Cython'):\n"
        "    if 'wheel ' + name.lower() not in said:\n"
        "        print(\"ModuleNotFoundError: No module named '\" + name + \"'\")\n"
        "        sys.exit(1)\n",
    )
    monkeypatch.setattr(python_envs, "creation", lambda *_a, **_k: [[sys.executable, "-c", MAKE, "--clear"], [str(pip), "pip", "install", "--python", "p", "x"]])
    assert envs.create().startswith("Python 3.")
    install = "pip install --python p"
    assert asked.read_text().splitlines() == [
        f"|{install} x", f"|{install} setuptools<82 wheel numpy<3", f"1|{install} x", f"|{install} setuptools<82 wheel cython", f"1|{install} x",
    ]


def test_a_python_that_uv_no_longer_has_is_not_proposed(envs, monkeypatch):
    monkeypatch.setattr(python_envs.ready_made, "last_python", lambda *_package: "3.7")
    envs.commands_are(MAKE, NOT_BUILT)
    assert "3.7" not in envs.create() and envs.too_old is None


def test_the_library_a_package_is_compiled_with_is_said_with_its_command(envs, monkeypatch):
    monkeypatch.setattr(python_envs, "package_manager", lambda: "dnf")
    monkeypatch.setattr(python_envs.ready_made, "last_python", lambda *_package: "")
    envs.commands_are(MAKE, "print('error: Failed to build `psycopg2==2.9.10`'); print('  Error: pg_config executable not found.'); raise SystemExit(1)")
    envs.create()
    assert envs.lacks == ("psycopg2", "libpq", "sudo dnf install libpq-devel")
    envs.commands_are(MAKE, "pass")
    envs.create()
    assert envs.lacks is None


def test_pypi_is_not_asked_about_a_package_of_another_index(envs, monkeypatch):
    monkeypatch.setattr(python_envs.ready_made, "last_python", lambda *_package: pytest.fail("asked"))
    (envs.root / "requirements.txt").write_text("--index-url https://packages.example.org/simple\nmatplotlib==3.2.2\n")
    envs.commands_are(MAKE, NOT_BUILT)
    assert "last made" not in envs.create()


def test_what_the_compiler_said_is_the_reason_not_its_whole_command():
    from candide.plugins.meson_jobs import Finished
    from candide.plugins.python_envs import _reason

    lines = ("   cccolutils.c:18:10: fatal error: krb5.h: No such file or directory", "   compilation terminated.", "   error: Command '['gcc', '-O3', '-c']' returned non-zero")
    assert _reason(Finished(1, False, 1.0, lines)) == "error: krb5.h: No such file or directory"


@pytest.mark.parametrize("package", ["--index-url=https://x.y/simple", "-e.", "../there", "git+https://x.y/z", "a.whl", "pytest-x @ https://x.y/z"])
def test_what_is_no_plain_name_of_a_package_is_never_given_to_the_installer(envs, monkeypatch, package):
    ran = []
    monkeypatch.setattr(envs, "change", lambda *_a, **_k: ran.append(1))
    with pytest.raises(ValueError, match="is not a package"):
        envs.install("numpy", package)
    assert ran == []
