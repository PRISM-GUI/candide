import subprocess
from pathlib import Path

import copier.errors
import pytest

from candide.core.new_project import NeedsTrust, NewProjectError, destination, generate, rewrite_answers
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
    generate(TEMPLATE, tmp_path / "p", {}, copy=copy, run=no_git)
    assert (tmp_path / "p").exists()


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
