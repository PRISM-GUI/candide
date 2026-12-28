import pathlib
import time

import pytest

from candide.core.python_env import PythonProject, read_project
from candide.core.python_needs import Installed
from candide.core.python_packages import (
    Package, adding, asked_by, forget_requirement, lacking, name_in, newest_in, note_requirement, packages, removing, requirement, updating,
    wanted_as,
)

PY = pathlib.Path("/p/.venv/bin/python")


@pytest.mark.parametrize("typed", ["numpy", "numpy>=2", " Foo.Bar_baz[a, b] >=1.2,<2 ", "x==1.*", "x~=1.0"])
def test_a_requirement(typed):
    assert requirement(typed) == typed.strip()


@pytest.mark.parametrize("typed", ["", "-r x", "--index-url=x", "./here", "a b", "git+https://x", "a @ https://x", "a; import os", "a>=", "a\nb", "x.zip", "a==1.zip", "a>=1.tar.gz", "a==1.whl [b]", "evil-1.0.TAR.GZ", "e.whl[a]", "a>=1 <2", "a" + "=1" * 200, "a>=1," * 40])
def test_not_a_requirement(typed):
    with pytest.raises(ValueError):
        requirement(typed)


@pytest.mark.parametrize(
    "said, name",
    [("Foo_Bar[x]>=1 ; python_version > '3'", "foo-bar"), ("a @ https://x/y", "a"), ("https://x/y", ""), ("git+https://x", ""), ("-e .", ""),
     ("./a", ""), ("a/b", ""), ("# a", ""), ("", "")],
)
def test_the_name_in_a_line(said, name):
    assert name_in(said) == name


def _install(environment, name, version, requires=(), summary=""):
    folder = environment / "lib/python3.14/site-packages" / f"{name}-{version}.dist-info"
    folder.mkdir(parents=True)
    lines = [f"Name: {name}", f"Version: {version}", f"Summary: {summary}", *(f"Requires-Dist: {need}" for need in requires)]
    (folder / "METADATA").write_text("Metadata-Version: 2.1\n" + "\n".join(lines) + "\n")


def test_what_is_installed_and_who_asks_for_it(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="p"\ndependencies=["Requests>=2", "gone"]\n[project.optional-dependencies]\ndocs=["sphinx"]\n'
        '[dependency-groups]\ndev=["sphinx", {include-group="x"}]\n'
    )
    env = tmp_path / ".venv"
    _install(env, "requests", "2.1", ["idna<4", "PySocks ; extra == 'socks'"], "HTTP")
    _install(env, "idna", "3.2")
    _install(env, "PySocks", "1")
    _install(env, "sphinx", "9")
    assert packages(tmp_path, env, read_project(tmp_path)) == [
        Package("gone", asked=("project",)),
        Package("requests", "2.1", "HTTP", ("project",)),
        Package("sphinx", "9", "", ("docs", "dev")),
        Package("idna", "3.2", "", (), ("requests",)),
        Package("PySocks", "1"),
    ]
    assert packages(tmp_path, tmp_path / "none", None) == []


def test_a_package_as_the_project_asks_for_it(tmp_path):
    (tmp_path / "requirements.txt").write_text("numpy<2  # for now\nzed\n")
    assert wanted_as(tmp_path, read_project(tmp_path), "NumPy") == ["numpy<2"]
    assert wanted_as(tmp_path, read_project(tmp_path), "other") == []


UV = PythonProject(by_uv=True, declared=True, extras=("docs",), groups=("dev",))
OWN = PythonProject(declared=True, extras=("docs",), groups=("dev",))


def test_the_commands_of_a_uv_project():
    assert adding(UV, PY, "a>=1", "", uv="uv") == [["uv", "add", "a>=1"]]
    assert adding(UV, PY, "a", "docs", uv="uv") == [["uv", "add", "--optional", "docs", "a"]]
    out = ["uv", "pip", "uninstall", "--python", str(PY), "a"]
    gone = [["uv", "remove", "--no-sync", "a"], ["uv", "remove", "--no-sync", "--group", "dev", "a"]]
    assert removing(UV, PY, "a", ("project", "dev"), uv="uv") == [*gone, out]
    made = Installed("", ("docs", "gone"), False)  # the extras it was made with stay
    assert removing(UV, PY, "a", ("project", "dev"), uv="uv", kept=made) == [*gone, ["uv", "sync", "--extra", "docs", "--no-install-project"]]
    assert removing(UV, PY, "a", (), uv="uv") == [out]
    assert updating(UV, PY, "a", ["a<2"], uv="uv") == [["uv", "lock", "--upgrade-package", "a"], ["uv", "sync", "--inexact"]]
    with pytest.raises(ValueError):
        adding(UV, PY, "a", "--dev", uv="uv")


def test_only_an_extra_or_a_group_is_kept_by_a_sync():
    project = PythonProject(by_uv=True, declared=True, extras=("docs",), groups=("dev",), parts=("packages/one",))
    made = Installed("", ("docs", "dev", "packages/one"), True)
    assert removing(project, PY, "a", ("project",), uv="uv", kept=made)[1] == ["uv", "sync", "--extra", "docs", "--group", "dev"]


def test_the_commands_of_a_project_without_a_lock():
    install = ["uv", "pip", "install", "--python", str(PY), "a"]
    assert adding(OWN, PY, "a", "new", uv="uv") == [install, ["uv", "add", "--frozen", "--group", "new", "a"]]
    assert removing(OWN, PY, "a", ("docs",), uv="uv")[1:] == [["uv", "remove", "--frozen", "--optional", "docs", "a"]]
    assert adding(PythonProject(files=("requirements.txt",)), PY, "a", "", uv="uv") == [install]
    assert adding(OWN, PY, "a", "", uv=None) == [[str(PY), "-I", "-m", "pip", "install", "a"]]
    assert removing(None, PY, "a", (), uv=None) == [[str(PY), "-I", "-m", "pip", "uninstall", "-y", "a"]]
    assert updating(OWN, PY, "a", ["a<2"], uv=None) == [[str(PY), "-I", "-m", "pip", "install", "a<2", "--upgrade"]]
    assert updating(OWN, PY, "a", [], uv="uv") == [["uv", "pip", "install", "--python", str(PY), "a", "--upgrade-package", "a"]]


def test_a_requirements_file(tmp_path):
    file = tmp_path / "requirements.txt"
    file.write_bytes(b"# ours\r\n-r base.txt\r\nFoo_bar==1  # why\r\nzed\r\n")
    note_requirement(file, "foo-bar>=2")
    assert file.read_bytes() == b"# ours\r\n-r base.txt\r\nfoo-bar>=2\r\nzed\r\n"
    note_requirement(file, "new")
    forget_requirement(file, "Zed")
    assert file.read_bytes() == b"# ours\r\n-r base.txt\r\nfoo-bar>=2\r\nnew\r\n"
    assert asked_by(tmp_path, read_project(tmp_path)) == {"foo-bar": ("requirements.txt",), "new": ("requirements.txt",)}


@pytest.mark.parametrize("text", [b"a==1 \\\n  --hash=sha256:00\n", b"\xff\xfe"])
def test_a_requirements_file_not_to_be_touched(tmp_path, text):
    file = tmp_path / "requirements.txt"
    file.write_bytes(text)
    with pytest.raises(ValueError, match="not changed"):
        note_requirement(file, "b")
    assert file.read_bytes() == text


def test_the_newer_versions():
    assert newest_in('[{"name":"Foo_b","version":"1","latest_version":"2"}]') == {"foo-b": "2"}


def test_a_long_text_is_refused_at_once():
    began = time.process_time()
    for typed in ("a" + ">=1" * 90 + "!", "a>=" + "1" * 290 + "/", "a" + "-" * 298, "a[" + "a," * 140):
        with pytest.raises(ValueError):
            requirement(typed)
    assert time.process_time() - began < 0.5


def test_what_an_environment_lacks(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="p"\ndependencies=["Requests>=2", "gone>=1", "old>2", "never; python_version<\'3.10\'", "odd ==="]\n'
        '[project.optional-dependencies]\ndocs=["sphinx"]\n'
    )
    env, project = tmp_path / "shared", read_project(tmp_path)
    assert lacking(tmp_path, project, env) == ()  # nothing is known of it
    _install(env, "requests", "2.1rc1")
    _install(env, "old", "2")
    (env / "bin").mkdir()
    (env / "bin" / "python").touch()
    (env / "pyvenv.cfg").write_text("version = 3.14.0\n")
    assert lacking(tmp_path, project, env) == ("gone>=1", "old>2")
    (env / "pyvenv.cfg").write_text("version = 3.9.0\n")
    assert "never; python_version<'3.10'" in lacking(tmp_path, project, env)
    (env / "pyvenv.cfg").write_text("version = 3.14.0\ninclude-system-site-packages = true\n")
    assert lacking(tmp_path, project, env) == ()


def test_a_requirements_file_says_what_is_lacking(tmp_path):
    (tmp_path / "requirements.txt").write_text("numpy>=2  # fast\n-e .\n")
    (tmp_path / "requirements-dev.txt").write_text("pytest\n")
    _install(tmp_path / "env", "scipy", "1")
    assert lacking(tmp_path, read_project(tmp_path), tmp_path / "env") == ("numpy>=2",)


def test_what_an_included_requirements_file_asks_is_lacking_too(tmp_path):
    (tmp_path / "requirements").mkdir()
    (tmp_path / "requirements.txt").write_text("-r requirements/base.txt\n-c limits.txt\n")
    (tmp_path / "requirements" / "base.txt").write_text("numpy>=2\n-r ../../outside.txt\n")
    (tmp_path / "limits.txt").write_text("idna<4\n")
    _install(tmp_path / "env", "scipy", "1")
    assert lacking(tmp_path, read_project(tmp_path), tmp_path / "env") == ("numpy>=2",)


def test_a_requirements_file_beside_a_project_table_is_not_a_group():
    project = PythonProject(declared=True, files=("requirements_dev.txt",))
    assert adding(project, PY, "a", "requirements_dev.txt", uv="uv") == [["uv", "pip", "install", "--python", str(PY), "a"]]
    assert removing(project, PY, "a", ("requirements_dev.txt",), uv="uv") == [["uv", "pip", "uninstall", "--python", str(PY), "a"]]


def test_a_project_of_poetry_keeps_its_own_packages():
    project = PythonProject(declared=True, by_poetry=True, extras=("docs",), groups=("dev",))
    install = ["uv", "pip", "install", "--python", str(PY), "a"]
    assert adding(project, PY, "a", "", uv="uv") == [install]
    assert adding(project, PY, "a", "docs", uv="uv") == [install]
    gone = [["uv", "pip", "uninstall", "--python", str(PY), "a"]]
    assert removing(project, PY, "a", ("project", "dev"), uv="uv") == gone
    assert removing(project, PY, "a", ("project", "dev"), uv="uv", kept=Installed("", ("docs",), False)) == gone
