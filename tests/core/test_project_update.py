import subprocess

import pytest

from candide.core.new_project import NeedsTrust, NewProjectError, generate
from candide.core.project_update import Made, made_from, update
from candide.core.templates import Template


def git(folder, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(folder), *args], check=True, capture_output=True)


def release(template, tag, **files):
    for name, text in files.items():
        (template / name.replace("__", ".")).write_text(text)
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
    (folder / "b.txt").write_text("b\nmine\n")
    git(folder, "commit", "-am", "mine")
    release(template, "v2.0", a__txt="one\nTWO\nthree\n", c__txt="new\n")
    done = update(folder, lambda source: True)
    assert (done.before, done.after) == ("v1.0", "v2.0") and done.conflicts == ()
    assert {"a.txt", "c.txt"} <= set(done.changed) and "b.txt" not in done.changed
    assert (folder / "a.txt").read_text() == "one\nTWO\nthree\n" and (folder / "b.txt").read_text() == "b\nmine\n"


def test_a_line_changed_by_both_is_a_conflict(made):
    template, folder = made
    (folder / "a.txt").write_text("one\nmine\nthree\n")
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


def test_a_folder_that_is_not_trusted_is_not_read_by_git(made):
    _template, folder = made
    with pytest.raises(NeedsTrust):
        update(folder, lambda source: False, run=lambda *_args, **_said: pytest.fail("ran"))


def test_a_template_that_runs_commands_needs_trust(made):
    def refuse(*_args, **said):
        import copier.errors

        assert said["unsafe"] is False
        raise copier.errors.UnsafeTemplateError(["tasks"])

    _template, folder = made
    (folder / ".copier-answers.yml").write_text("_src_path: gh:x/y\n_commit: v1\n")
    with pytest.raises(NeedsTrust):
        update(folder, lambda source: False, run=refuse)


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
