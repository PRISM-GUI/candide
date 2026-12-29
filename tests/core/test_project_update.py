import json
import os
import shutil
import subprocess

import pytest

from candide.core import new_project, project_update
from candide.core.new_project import NeedsTrust, NewProjectError, generate
from candide.core.project_update import Made, made_from, update
from candide.core.templates import Template


def git(folder, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(folder), *args], check=True, capture_output=True)


def _written(path, text):
    """A file of a template or of a project, with the line endings git keeps in it: Windows writes `\\r\\n` by itself, which Git
    for Windows then reads as a change of every line."""
    path.write_text(text, newline="\n")


def release(template, tag, **files):
    for name, text in files.items():
        _written(template / name.replace("__", "."), text)
    git(template, "add", ".")
    git(template, "commit", "-m", tag)
    git(template, "tag", tag)


@pytest.fixture
def made(tmp_path):
    template, folder = tmp_path / "template", tmp_path / "project"
    template.mkdir()
    git(template, "init", "-b", "main")
    (template / "{{ _copier_conf.answers_file }}.jinja").write_text("{{ _copier_answers | to_nice_yaml }}")
    release(template, "v1.0", copier__yml="name:\n  type: str\n  default: x\n", a__txt="one\ntwo\nthree\n", b__txt="b\n")
    # From the repository itself, for its release to be in the answers.
    generate(Template("T", str(template), {}, False, True), folder, {"name": "mine"}, unsafe=True)
    return template, folder


def test_the_newest_release_is_merged_with_the_users_changes(made):
    template, folder = made
    assert made_from(folder) == Made(str(template), "v1.0")
    (folder / "b.txt").write_text("b\nmine\n", newline="\n")
    git(folder, "commit", "-am", "mine")
    release(template, "v2.0", a__txt="one\nTWO\nthree\n", c__txt="new\n")
    done = update(folder, lambda source: True)
    assert (done.before, done.after) == ("v1.0", "v2.0") and done.conflicts == ()
    assert {"a.txt", "c.txt"} <= set(done.changed) and "b.txt" not in done.changed
    assert (folder / "a.txt").read_text() == "one\nTWO\nthree\n" and (folder / "b.txt").read_text() == "b\nmine\n"


def test_a_line_changed_by_both_is_a_conflict(made):
    template, folder = made
    _written(folder / "a.txt", "one\nmine\nthree\n")
    git(folder, "commit", "-am", "mine")
    release(template, "v2.0", a__txt="one\ntheirs\nthree\n")
    done = update(folder, lambda source: True)
    assert done.conflicts == ("a.txt",) and "a.txt" in done.changed
    assert "<<<<<<<" in (folder / "a.txt").read_text()


def test_changes_not_committed_stop_the_update(made):
    template, folder = made
    release(template, "v2.0", a__txt="new\n")
    (folder / "a.txt").write_text("mine\n")
    with pytest.raises(NewProjectError, match="Commit or put aside"):
        update(folder, lambda source: True)
    assert (folder / "a.txt").read_text() == "mine\n"


@pytest.mark.parametrize("source", ["", "gh:x/y", "git+file://{}", "file://{}/.git", "https://example.org/x.git"])
def test_nothing_of_a_template_that_is_not_trusted_is_read(made, source):
    template, folder = made
    if source:
        (folder / ".copier-answers.yml").write_text(f"_src_path: {source.format(template)}\n_commit: v1.0\n")
    with pytest.raises(NeedsTrust):
        update(folder, lambda source: False, run=lambda *_args, **_said: pytest.fail("ran"))


@pytest.mark.parametrize("release", ["", "4f2a91c", "1234567", "v1.0-3-g4f2a91c", "refs/pull/3/head", "--orphan=x", "v1.0\nx"])
def test_a_project_that_names_no_release_is_not_updated(tmp_path, release):
    (tmp_path / ".copier-answers.yml").write_text(f"_src_path: gh:PRISM-GUI/PRISM\n_commit: {json.dumps(release)}\n")
    with pytest.raises(NewProjectError, match="which release"):
        update(tmp_path, lambda source: True, run=lambda *_args, **_said: pytest.fail("ran"))


@pytest.mark.parametrize("release", ["v1", "1.0", "v0.1.16", "v2.0rc1"])
def test_releases_as_projects_name_them(tmp_path, release):
    (tmp_path / ".copier-answers.yml").write_text(f"_src_path: gh:PRISM-GUI/PRISM\n_commit: {release!r}\n")
    git = ("git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.com")
    for words in (("init",), ("add", "."), ("commit", "-m", "made")):
        subprocess.run([*git, *words], check=True, capture_output=True)
    ran = []
    update(tmp_path, lambda source: False, run=lambda *_args, **said: ran.append(said["unsafe"]))
    assert ran == [True]


@pytest.mark.parametrize("answers", ["", "- a", "_src_path: 3", "_src_path: [", None])
def test_a_project_not_from_a_template(tmp_path, answers):
    if answers is not None:
        (tmp_path / ".copier-answers.yml").write_text(answers)
    assert made_from(tmp_path) is None
    with pytest.raises(NewProjectError, match="not made from a template"):
        update(tmp_path, lambda source: True)


def test_a_source_that_git_would_take_for_an_option(tmp_path):
    (tmp_path / ".copier-answers.yml").write_text('_src_path: "--upload-pack=x.git"\n')
    with pytest.raises(NewProjectError, match="Not a template"):
        update(tmp_path, lambda source: True, run=lambda *_args, **_said: pytest.fail("ran"))


@pytest.mark.skipif(os.name == "nt", reason="a pipe is Unix's")
def test_a_pipe_where_the_answers_are_is_refused_at_once(tmp_path):
    os.mkfifo(tmp_path / ".copier-answers.yml")
    assert made_from(tmp_path) is None


PRISM_QUESTIONS = """name:
  type: str
  default: x
prism_ref:
  type: str
  when: false
  default: "{{ _copier_conf.vcs_ref_hash or 'main' }}"
"""
FLOOR = """{% if prism_ref.startswith('v') %}"prism-gui>={{ prism_ref[1:] }}"{% else %}"prism-gui"{% endif %}"""


@pytest.fixture
def app(tmp_path, monkeypatch):
    """A PRISM app, as New Project makes it: from the wheel's copy of the templates, pinned to its release."""
    template, folder, wheel = tmp_path / "PRISM", tmp_path / "app", tmp_path / "wheel"
    monkeypatch.setattr(new_project, "_PRISM_SOURCE", str(template))
    monkeypatch.setattr(project_update, "_PRISM_SOURCE", str(template))
    (template / "subprojects").mkdir(parents=True)
    git(template, "init", "-b", "main")
    (template / "{{ _copier_conf.answers_file }}.jinja").write_text("{{ _copier_answers | to_nice_yaml }}")
    _written(template / "subprojects" / "prism.wrap.jinja", "[wrap-git]\nrevision = {{ prism_ref }}\n")
    _written(template / "pyproject.toml.jinja", f"[project]\ndependencies = [{FLOOR}]\n")
    release(template, "v0.1.9", copier__yml=PRISM_QUESTIONS, a__txt="one\n")
    shutil.copytree(template, wheel, ignore=shutil.ignore_patterns(".git"))
    generate(Template("T", str(wheel), {"kind": "python_app"}, True, True), folder, {"name": "mine"}, version="0.1.9")
    return template, folder


def _pins(folder):
    return (folder / "pyproject.toml").read_text(), (folder / "subprojects" / "prism.wrap").read_text()


def test_an_update_raises_the_version_of_prism_an_app_asks_for(app):
    template, folder = app
    assert ">=0.1.9" in _pins(folder)[0] and "revision = v0.1.9" in _pins(folder)[1]
    for tag in ("v0.1.10", "v0.2.0"):
        release(template, tag, a__txt=f"{tag}\n")
        done = update(folder, lambda source: False)
        assert done.conflicts == () and done.after == tag
        assert f'"prism-gui>={tag[1:]}"' in _pins(folder)[0] and f"revision = {tag}\n" in _pins(folder)[1]
        git(folder, "commit", "-am", tag)


def test_an_app_that_does_not_pin_a_release_is_left_so(app):
    template, folder = app
    _written(folder / "pyproject.toml", '[project]\ndependencies = ["prism-gui"]\n')
    (folder / "subprojects" / "prism.wrap").unlink()
    git(folder, "commit", "-am", "mine")
    release(template, "v0.2.0", a__txt="two\n")
    assert update(folder, lambda source: False).conflicts == ()
    assert '"prism-gui"' in (folder / "pyproject.toml").read_text()


def test_a_git_command_that_fails_is_not_taken_for_no_change(tmp_path):
    with pytest.raises(NewProjectError, match="was updated, but git could not say what changed"):
        project_update._names(tmp_path, "diff", "--name-only", "HEAD")
