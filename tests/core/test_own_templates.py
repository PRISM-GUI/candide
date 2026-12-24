"""The plain templates Candide ships: what they make builds, and its tests pass."""

import ast
import json
import shutil
import subprocess
import sys
import tomllib

import pytest

from candide.core.copier_form import default_of, error_of, load_questions
from candide.core.new_project import generate
from candide.core.templates import own_templates

MESON, PYTHON = own_templates()
HOSTILE = 'a "quoted" \\ {{ 7 * 7 }} """ line'


def made(tmp_path, template, **answers):
    folder = tmp_path / "made"
    generate(template, folder, {"project_name": "My tool", **answers})
    return folder


def files(folder):
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file() and ".git/" not in p.as_posix() + "/"}


@pytest.mark.skipif(not shutil.which("c++") or not shutil.which("cc") or sys.platform == "win32", reason="no compiler")
@pytest.mark.parametrize("language", ["cpp", "c"])
@pytest.mark.parametrize("kind", ["program", "library"])
def test_a_meson_project_builds_and_its_test_passes(tmp_path, language, kind):
    folder = made(tmp_path, MESON, language=language, kind=kind)
    meson = [sys.executable, "-P", "-m", "mesonbuild.mesonmain"]
    done = subprocess.run([*meson, "setup", "build", "--fatal-meson-warnings", "-Dwerror=true"], cwd=folder, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout
    for step in ("compile", "test"):
        done = subprocess.run([*meson, step, "-C", "build"], cwd=folder, capture_output=True, text=True)
        assert done.returncode == 0, done.stdout
    if kind == "program":
        assert subprocess.run([folder / "build" / "my_tool"], capture_output=True, text=True).stdout == "2 + 3 = 5\n"
    assert (folder / "src" / f"main.{language}").exists() == (kind == "program")


@pytest.mark.parametrize("command", [True, False])
def test_a_python_package_runs_its_test(tmp_path, command):
    folder = made(tmp_path, PYTHON, command=command, description=HOSTILE, author=HOSTILE)
    project = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["description"] == HOSTILE and project["project"]["name"] == "my-tool"
    assert project["project"].get("scripts") == ({"my-tool": "my_tool.__main__:main"} if command else None)
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "pythonpath=src"], cwd=folder, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stdout
    if command:
        run = [sys.executable, "-m", "my_tool", "2", "3"]
        assert subprocess.run(run, cwd=folder / "src", capture_output=True, text=True).stdout == "5\n"
    for file in folder.rglob("*.py"):
        ast.parse(file.read_text(encoding="utf-8"))


@pytest.mark.parametrize("template", [MESON, PYTHON])
def test_what_is_not_wanted_is_left_out_and_nothing_is_left_of_the_template(tmp_path, template):
    folder = made(tmp_path, template, license="none", github_ci=False)
    there = files(folder)
    assert "LICENSE" not in there and not any(name.startswith(".github") for name in there)
    assert "README.md" in there and ".gitignore" in there and not any("{" in name or name.endswith(".jinja") for name in there)
    log = subprocess.run(["git", "-C", str(folder), "status", "--porcelain"], capture_output=True, text=True)
    assert log.stdout == ""


def test_the_ci_of_a_package_tests_each_python_from_the_oldest(tmp_path):
    text = (made(tmp_path, PYTHON, python="3.13") / ".github" / "workflows" / "ci.yml").read_text()
    assert 'python: ["3.13", "3.14"]' in text and "python-version: ${{ matrix.python }}" in text


@pytest.mark.parametrize("template", [MESON, PYTHON])
def test_the_form_can_ask_everything(template):
    import pathlib

    questions = {q.name: q for q in load_questions(pathlib.Path(template.source) / "copier.yml", {})}
    assert {"project_name", "project_slug", "license", "github_ci"} <= questions.keys()
    slug = questions["project_slug"]
    assert default_of(slug, {"project_name": "3D Things"}) == "p_3d_things"
    assert error_of(slug, {"project_slug": "class"}) and error_of(slug, {"project_slug": "a-b"}) and not error_of(slug, {"project_slug": "a_b"})
    json.dumps([q.default for q in questions.values()])
