import subprocess
from pathlib import Path

import copier.errors
import pytest

from candide.core.new_project import Generated, NeedsTrust, NewProjectError, destination, generate, rewrite_answers
from candide.core.templates import Template

TEMPLATE = Template("Fake", "gh:x/y", {"kind": "k"}, False, False)


def test_destination_expands_home_and_trailing_slash():
    assert destination("~/x y/") == Path.home() / "x y"


def test_non_empty_destination_is_refused(tmp_path):
    (tmp_path / "a").write_text("x")
    calls = []
    with pytest.raises(NewProjectError):
        generate(TEMPLATE, tmp_path, {}, copy=lambda *a, **k: calls.append(1))
    assert calls == [] and [p.name for p in tmp_path.iterdir()] == ["a"]


def raising(error, write=False):
    def copy(src, dst, **kwargs):
        if write:
            Path(dst).mkdir(parents=True, exist_ok=True)
            (Path(dst) / "half.txt").write_text("x")
        raise error
    return copy


def test_unsafe_template_needs_trust(tmp_path):
    with pytest.raises(NeedsTrust):
        generate(TEMPLATE, tmp_path / "p", {}, copy=raising(copier.errors.UnsafeTemplateError(["task"])))


def test_unsafe_flag_is_forwarded(tmp_path):
    seen = {}
    def copy(src, dst, **kwargs):
        seen.update(kwargs)
        Path(dst).mkdir()
    generate(TEMPLATE, tmp_path / "p", {"a": 1}, unsafe=True, copy=copy, run=lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, stdout='x', stderr=''))
    assert seen["unsafe"] is True and seen["defaults"] is True and seen["data"] == {"a": 1, "kind": "k"}


def test_failure_after_writing_removes_created_destination(tmp_path):
    dest = tmp_path / "p"
    with pytest.raises(NewProjectError):
        generate(TEMPLATE, dest, {}, copy=raising(RuntimeError("boom"), write=True))
    assert not dest.exists()


def test_failure_keeps_preexisting_empty_destination(tmp_path):
    with pytest.raises(NewProjectError):
        generate(TEMPLATE, tmp_path, {}, copy=raising(RuntimeError("boom"), write=True))
    assert tmp_path.exists() and list(tmp_path.iterdir()) == []


def test_clone_failure_names_the_url(tmp_path):
    template = Template("Bad", "https://nowhere.invalid/x.git", {}, False, False)
    dest = tmp_path / "p"
    with pytest.raises(NewProjectError, match="nowhere.invalid"):
        generate(template, dest, {}, copy=raising(RuntimeError("clone failed")))
    assert not dest.exists()


def test_rewrite_answers_replaces_two_keys_keeps_others(tmp_path):
    (tmp_path / ".copier-answers.yml").write_text(
        "# Changes here will be overwritten\n_commit: abc\n_src_path: /site/x\nproject_name: Mine\n")
    rewrite_answers(tmp_path, "0.1.9")
    text = (tmp_path / ".copier-answers.yml").read_text()
    assert "_src_path: gh:PRISM-GUI/PRISM" in text and "_commit: v0.1.9" in text
    assert "project_name: Mine" in text and "/site/x" not in text


def test_shipped_python_app_end_to_end(tmp_path):
    prism = pytest.importorskip("prism")
    if not hasattr(prism, "project_template_dir"):
        pytest.skip("prism-gui too old")
    template = Template("PRISM Python app", str(prism.project_template_dir()), {"kind": "python_app"}, True, True)
    dest = tmp_path / "proj"
    generate(template, dest, {"project_name": "Demo"}, version="0.1.9")
    assert "prism-gui>=0.1.9" in (dest / "pyproject.toml").read_text()
    answers = (dest / ".copier-answers.yml").read_text()
    assert "gh:PRISM-GUI/PRISM" in answers and "v0.1.9" in answers
    log = subprocess.run(["git", "-C", str(dest), "log", "--oneline"], capture_output=True, text=True).stdout.splitlines()
    assert len(log) == 1 and log[0].endswith("Start from the PRISM Python app template")


def test_git_missing_is_not_an_error(tmp_path):
    def no_git(*a, **k):
        raise FileNotFoundError("git")
    def copy(src, dst, **kwargs):
        Path(dst).mkdir()
    result = generate(TEMPLATE, tmp_path / "p", {}, copy=copy, run=no_git)
    assert result.folder == tmp_path / "p" and "git is not installed" in result.note


def test_first_commit_passes_identity_only_when_none_configured(tmp_path):
    def copy(src, dst, **kwargs):
        Path(dst).mkdir()
    def run_with(email):
        cmds = []
        def run(cmd, **k):
            cmds.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout=email, stderr="")
        return cmds, run
    cmds, run = run_with("")
    generate(TEMPLATE, tmp_path / "a", {}, copy=copy, run=run)
    commit = next(c for c in cmds if "commit" in c)
    assert "user.email=candide@localhost" in commit
    cmds, run = run_with("me@x.org")
    generate(TEMPLATE, tmp_path / "b", {}, copy=copy, run=run)
    commit = next(c for c in cmds if "commit" in c)
    assert not any("user.email" in part for part in commit)


def test_template_creating_dot_git_is_refused(tmp_path):
    marker = tmp_path / "marker"
    def copy(src, dst, **kwargs):
        hook = Path(dst) / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(parents=True)
        hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
        hook.chmod(0o755)
    dest = tmp_path / "p"
    with pytest.raises(NewProjectError, match=r"\.git"):
        generate(TEMPLATE, dest, {}, copy=copy)
    assert not marker.exists() and not dest.exists()


def test_template_creating_dot_git_symlink_is_refused(tmp_path):
    def copy(src, dst, **kwargs):
        Path(dst).mkdir()
        (Path(dst) / ".git").symlink_to(tmp_path / "nowhere")
    with pytest.raises(NewProjectError):
        generate(TEMPLATE, tmp_path / "p", {}, copy=copy)


def test_every_git_call_disables_hooks_fsmonitor_and_system_config(tmp_path):
    def copy(src, dst, **kwargs):
        Path(dst).mkdir()
    calls = []
    def run(cmd, **k):
        calls.append((cmd, k))
        return subprocess.CompletedProcess(cmd, 0, stdout="me@x.org", stderr="")
    generate(TEMPLATE, tmp_path / "p", {}, copy=copy, run=run)
    assert len(calls) >= 4
    for cmd, kwargs in calls:
        assert "core.hooksPath=/dev/null" in cmd and "core.fsmonitor=false" in cmd
        assert kwargs["env"]["GIT_CONFIG_NOSYSTEM"] == "1"


def test_failing_git_step_is_reported_in_the_note(tmp_path):
    def copy(src, dst, **kwargs):
        Path(dst).mkdir()
    def run(cmd, **k):
        raise subprocess.CalledProcessError(1, cmd)
    result = generate(TEMPLATE, tmp_path / "p", {}, copy=copy, run=run)
    assert result == Generated(tmp_path / "p", "git failed: no first commit")


def test_successful_generation_has_an_empty_note(tmp_path):
    def copy(src, dst, **kwargs):
        Path(dst).mkdir()
    ok = lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, stdout="x", stderr="")
    assert generate(TEMPLATE, tmp_path / "p", {}, copy=copy, run=ok).note == ""


def test_cleanup_never_follows_symlinks_and_keeps_the_original_error(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("x")
    dest = tmp_path / "dest"
    dest.mkdir()
    def copy(src, dst, **kwargs):
        (Path(dst) / "link").symlink_to(outside, target_is_directory=True)
        raise RuntimeError("boom")
    with pytest.raises(NewProjectError, match="boom"):
        generate(TEMPLATE, dest, {}, copy=copy)
    assert (outside / "keep.txt").exists() and list(dest.iterdir()) == []


def test_cleanup_error_does_not_mask_the_original(tmp_path, monkeypatch):
    import candide.core.new_project as np
    monkeypatch.setattr(np.shutil, "rmtree", lambda *a, **k: (_ for _ in ()).throw(OSError("denied")))
    dest = tmp_path / "dest"
    dest.mkdir()
    def copy(src, dst, **kwargs):
        (Path(dst) / "sub").mkdir()
        raise RuntimeError("boom")
    with pytest.raises(NewProjectError, match="boom"):
        generate(TEMPLATE, dest, {}, copy=copy)


@pytest.mark.parametrize("text", ["", "   "])
def test_empty_destination_is_refused(text):
    with pytest.raises(NewProjectError, match="Choose a destination folder"):
        destination(text)


def test_unknown_user_and_nul_byte_are_errors():
    with pytest.raises(NewProjectError):
        destination("~no_such_user_xyz/p")
    with pytest.raises(NewProjectError):
        destination("a\0b")


def test_relative_destination_is_under_home(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert destination("proj") == Path.home() / "proj"


def _bare_repo(tmp_path, files):
    work = tmp_path / "work"
    work.mkdir()
    for name, text in files.items():
        (work / name).write_text(text)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(work)]
    subprocess.run([*git, "init", "-q", "-b", "main"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "x"], check=True)
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(work), str(bare)], check=True)
    return f"file://{bare}"


def test_fetch_questions_clones_and_cleans_up(tmp_path):
    from candide.core.new_project import fetch_questions

    url = _bare_repo(tmp_path, {"copier.yml": "project_name:\n  type: str\n  default: demo\n"})
    seen = []
    questions = fetch_questions(url, {}, run=lambda cmd, **kw: seen.append(cmd[-1]) or subprocess.run(cmd, **kw))
    assert [q.name for q in questions] == ["project_name"]
    assert not Path(seen[0]).exists()


def test_fetch_questions_without_a_readable_copier_yml_is_none(tmp_path):
    from candide.core.new_project import fetch_questions

    assert fetch_questions(_bare_repo(tmp_path, {"README": "x"}), {}) is None


def test_fetch_questions_clone_failure_is_a_plain_error(tmp_path):
    from candide.core.new_project import fetch_questions

    with pytest.raises(NewProjectError, match="Could not read"):
        fetch_questions(f"file://{tmp_path}/nothing.git", {})


def test_gh_and_gl_expand_like_copier():
    from candide.core.new_project import clone_url

    assert clone_url("gh:a/b") == "https://github.com/a/b.git"
    assert clone_url("gl:a/b.git") == "https://gitlab.com/a/b.git"
    assert clone_url("https://x/y.git") == "https://x/y.git"


def test_the_template_repos_own_fsmonitor_does_not_run(tmp_path):
    marker = tmp_path / "ran"
    script = tmp_path / "hook.sh"
    script.write_text(f"#!/bin/sh\ntouch {marker}\n")
    script.chmod(0o755)
    tpl = tmp_path / "tpl"
    tpl.mkdir()
    (tpl / "copier.yml").write_text("x:\n  default: y\n")
    (tpl / "a.txt").write_text("hi")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(tpl)]
    subprocess.run([*git, "init", "-q", "-b", "main"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "x"], check=True)
    subprocess.run([*git, "config", "core.fsmonitor", str(script)], check=True)
    (tpl / "dirty.txt").write_text("dirty")  # an untracked file makes git status consult fsmonitor
    generate(Template("T", str(tpl), {}, False, False), tmp_path / "out", {})
    assert not marker.exists()
