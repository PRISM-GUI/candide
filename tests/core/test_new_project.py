import os
import subprocess
from pathlib import Path

import copier.errors
import pytest

from candide.core.trust import Trust
from candide.core.new_project import Generated, NeedsTrust, NewProjectError, destination, folder_name, generate, rewrite_answers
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


@pytest.mark.skipif(os.name == "nt", reason="Windows does not look users up")
def test_an_unknown_user_is_an_error():
    with pytest.raises(NewProjectError):
        destination("~no_such_user_xyz/p")


@pytest.mark.skipif(os.name == "nt", reason="resolving such a path is no error on Windows")
def test_a_nul_byte_is_an_error():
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
    assert Path(seen[-1]).name.startswith("candide-template-") and not Path(seen[-1]).exists()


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


def _git_template_with_clean_filter(tmp_path, marker):
    tpl = tmp_path / "tpl"
    tpl.mkdir()
    (tpl / "copier.yml").write_text("x:\n  default: y\n")
    (tpl / ".copier-answers.yml.jinja").write_text("{{ _copier_answers|to_nice_yaml }}")
    (tpl / "a.txt").write_text("hi")
    (tpl / ".gitattributes").write_text("* filter=evil\n")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(tpl)]
    subprocess.run([*git, "init", "-q", "-b", "main"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "x"], check=True)
    subprocess.run([*git, "config", "filter.evil.clean", f"touch {marker}; cat"], check=True)
    os.utime(tpl / "a.txt", (1, 1))  # stale stat data, as after extracting an archive: git re-hashes through the filter
    return tpl


def test_an_untrusted_local_template_runs_no_git_in_the_users_folder(tmp_path):
    marker = tmp_path / "ran"
    tpl = _git_template_with_clean_filter(tmp_path, marker)
    generate(Template("T", str(tpl), {}, False, False), tmp_path / "out", {})
    assert not marker.exists()
    assert (tmp_path / "out" / "a.txt").read_text() == "hi"
    assert f"_src_path: {tpl}" in (tmp_path / "out" / ".copier-answers.yml").read_text()


def test_the_temporary_copy_is_removed_on_every_path(tmp_path):
    tpl = _git_template_with_clean_filter(tmp_path, tmp_path / "ran")
    sources = []

    def copy(src, dst, **kwargs):
        sources.append(src)
        raise RuntimeError("boom")

    with pytest.raises(NewProjectError):
        generate(Template("T", str(tpl), {}, False, False), tmp_path / "out", {}, copy=copy)
    assert sources[0] != str(tpl) and not Path(sources[0]).exists()


def test_the_copy_has_no_dot_git_and_keeps_symlinks_as_links(tmp_path):
    tpl = _git_template_with_clean_filter(tmp_path, tmp_path / "ran")
    (tpl / "link").symlink_to("/etc/hostname")
    seen = {}

    def copy(src, dst, **kwargs):
        seen["git"] = (Path(src) / ".git").exists()
        seen["link"] = (Path(src) / "link").is_symlink()
        Path(dst).mkdir()

    generate(Template("T", str(tpl), {}, False, False), tmp_path / "out", {}, copy=copy,
             run=lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, stdout="x", stderr=""))
    assert seen == {"git": False, "link": True}


def test_a_trusted_or_shipped_template_is_given_to_copier_as_is(tmp_path):
    tpl = _git_template_with_clean_filter(tmp_path, tmp_path / "ran")
    sources = []

    def copy(src, dst, **kwargs):
        sources.append(src)
        Path(dst).mkdir()

    quiet = lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, stdout="x", stderr="")
    generate(Template("T", str(tpl), {}, False, True), tmp_path / "a", {}, unsafe=True, copy=copy, run=quiet)
    generate(Template("T", str(tpl), {}, True, True), tmp_path / "b", {}, copy=copy, run=quiet)
    assert sources == [str(tpl), str(tpl)]


def test_two_generations_never_overlap_inside_copier(tmp_path):
    import threading
    import time

    inside, overlaps = [], []

    def copy(src, dst, **kwargs):
        inside.append(1)
        overlaps.append(len(inside))
        time.sleep(0.2)
        inside.pop()
        Path(dst).mkdir()

    quiet = lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, stdout="x", stderr="")
    threads = [threading.Thread(target=generate, args=(TEMPLATE, tmp_path / n, {}),
                                kwargs={"copy": copy, "run": quiet}) for n in "ab"]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert overlaps == [1, 1]


def test_a_symlink_loop_in_the_destination_is_a_plain_error(tmp_path, monkeypatch):
    def loop(self, strict=False):
        raise OSError(40, "Too many levels of symbolic links")

    monkeypatch.setattr(Path, "resolve", loop)  # Python 3.13+ raises this for a real loop
    with pytest.raises(NewProjectError):
        destination("loop/p")


def _answers_after(tmp_path, version):
    seen = {}

    def copy(src, dst, **kwargs):
        seen.update(kwargs["data"])
        Path(dst).mkdir()
        (Path(dst) / ".copier-answers.yml").write_text("_commit: abc\n_src_path: /site/x\nname: n\n")

    shipped = Template("S", "/site/x", {"kind": "k"}, True, True)
    generate(shipped, tmp_path / "p", {}, copy=copy, version=version,
             run=lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, stdout="x", stderr=""))
    return seen["prism_ref"], (tmp_path / "p" / ".copier-answers.yml").read_text()


def test_a_release_version_pins_its_tag(tmp_path):
    ref, answers = _answers_after(tmp_path, "0.1.9")
    assert ref == "v0.1.9" and "_commit: v0.1.9" in answers and "_src_path: gh:PRISM-GUI/PRISM" in answers


@pytest.mark.parametrize("version", ["0.1.10.dev3+gabc", "0.1.9+local", "0.2.0rc1", None])
def test_a_dev_or_unknown_version_pins_main_and_records_no_tag(tmp_path, version):
    ref, answers = _answers_after(tmp_path, version)
    assert ref == "main" and "_commit" not in answers
    assert "_src_path: gh:PRISM-GUI/PRISM" in answers and "/site/x" not in answers and "name: n" in answers


def test_fetch_questions_reads_copier_yaml_too(tmp_path):
    from candide.core.new_project import fetch_questions

    questions = fetch_questions(_bare_repo(tmp_path, {"copier.yaml": "n:\n  type: str\n"}), {})
    assert [q.name for q in questions] == ["n"]


def _template_with_answers_symlink(tmp_path, target):
    tpl = tmp_path / "tpl"
    tpl.mkdir()
    (tpl / "copier.yml").write_text("_preserve_symlinks: true\n")
    (tpl / ".copier-answers.yml").symlink_to(target)
    (tpl / "a.txt").write_text("hi")
    return tpl


def test_an_answers_file_symlink_is_never_written_through(tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("line1\n# comment\nline3\n")
    tpl = _template_with_answers_symlink(tmp_path, "../victim.txt")
    result = generate(Template("T", str(tpl), {}, False, False), tmp_path / "out", {})
    assert victim.read_text() == "line1\n# comment\nline3\n"
    assert "answers" in result.note


@pytest.mark.skipif(os.name == "nt", reason="no such folder name on Windows")
def test_answers_values_are_quoted(tmp_path):
    import yaml

    tpl = tmp_path / "a: b # c"
    tpl.mkdir()
    (tpl / "copier.yml").write_text("")
    (tpl / "{{ _copier_conf.answers_file }}.jinja").write_text("# Changes here will be overwritten by Copier\n{{ _copier_answers|to_nice_yaml }}")
    generate(Template("T", str(tpl), {}, False, False), tmp_path / "out", {})
    answers = yaml.safe_load((tmp_path / "out" / ".copier-answers.yml").read_text())
    assert answers["_src_path"] == str(tpl)


def _tagged(tmp_path, *tags):
    """A template whose question is named after the commit's tag, `newest` for the commit after them all."""
    work = tmp_path / "tagged"
    work.mkdir()
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(work)]
    subprocess.run([*git, "init", "-q", "-b", "main"], check=True)
    for tag in (*tags, None):
        (work / "copier.yml").write_text(f"{'q' + tag.replace('.', '_').replace('-', '_') if tag else 'newest'}:\n  type: str\n")
        subprocess.run([*git, "add", "."], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "x"], check=True)
        if tag:
            subprocess.run([*git, "tag", tag], check=True)
    return work


@pytest.mark.parametrize("tags, asked", [
    (("v1.9", "v1.10", "v1.2"), "qv1_10"),
    (("v1.0", "v2.0rc1", "nightly"), "qv1_0"),
    (("nightly",), "newest"),
    ((), "newest"),
])
def test_the_questions_are_those_of_the_release_copier_generates_from(tmp_path, tags, asked):
    from candide.core.new_project import fetch_questions

    work = _tagged(tmp_path, *tags)
    assert [q.name for q in fetch_questions(f"file://{work}", {})] == [asked]
    assert [q.name for q in fetch_questions(str(work), {})] == [asked]


def test_git_plus_is_what_copier_takes_it_for(tmp_path):
    from candide.core.new_project import clone_url, fetch_questions

    assert clone_url("git+https://example.org/x") == "https://example.org/x"
    assert clone_url("git+ssh://git@example.org/x.git") == "ssh://git@example.org/x.git"
    url = _bare_repo(tmp_path, {"copier.yml": "n:\n  type: str\n"})
    assert [q.name for q in fetch_questions(f"git+{url}", {})] == ["n"]


@pytest.mark.parametrize("source", ["-u./x", "git+--upload-pack=touch x"])
def test_a_source_is_never_an_option_of_git(tmp_path, source):
    from candide.core.new_project import fetch_questions

    with pytest.raises(NewProjectError):
        fetch_questions(source, {}, run=lambda *_args, **_said: pytest.fail("ran"))


@pytest.mark.parametrize("name, folder", [
    ("My Project", "My Project"),
    ("Modèle d'été", "Modèle d'été"),
    ("//computer/share", "_computer_share"),
    ("\\\\computer\\share", "_computer_share"),
    ("C:x", "C_x"),
    ("..", "project"),
    ("../../.ssh", "_.._.ssh"),
    ("", "project"),
])  # fmt: skip
def test_a_template_proposes_one_folder_and_leads_nowhere_else(name, folder, tmp_path):
    assert folder_name(name) == folder and (tmp_path / folder_name(name)).resolve().parent == tmp_path.resolve()


def test_a_project_of_an_untrusted_template_is_asked_about_even_in_a_trusted_folder(tmp_path):
    source = tmp_path / "elsewhere"
    source.mkdir()
    (source / "copier.yml").write_text("name:\n  type: str\n  default: demo\n")
    (source / "a.txt").write_text("a")
    (tmp_path / "code").mkdir()
    Trust().trust(tmp_path / "code")
    template = Template("Elsewhere", str(source), {}, False, False)
    assert not Trust().trusts(generate(template, tmp_path / "code/asked", {}).folder)
    assert Trust().trusts(generate(template, tmp_path / "code/known", {}, unsafe=True).folder)


def test_without_a_way_to_ask_about_it_no_project_is_made(tmp_path, monkeypatch):
    source = tmp_path / "elsewhere"
    source.mkdir()
    (source / "copier.yml").write_text("name:\n  type: str\n")

    def refused(_trust, _folder):
        raise ValueError("ask.json cannot be read")

    monkeypatch.setattr(Trust, "ask_about", refused)
    with pytest.raises(NewProjectError, match="ask.json"):
        generate(Template("Elsewhere", str(source), {}, False, False), tmp_path / "made", {})
    assert not (tmp_path / "made").exists()


def test_a_template_refused_leaves_no_question_about_the_folder(tmp_path):
    from copier.errors import UnsafeTemplateError

    source = tmp_path / "elsewhere"
    source.mkdir()
    (source / "copier.yml").write_text("name:\n  type: str\n")
    (tmp_path / "code").mkdir()
    Trust().trust(tmp_path / "code")
    template = Template("Elsewhere", str(source), {}, False, False)

    def refuse(_source, _dest, **_how):
        raise UnsafeTemplateError(["tasks"])

    with pytest.raises(NeedsTrust):
        generate(template, tmp_path / "code/made", {}, copy=refuse)
    assert Trust().trusts(tmp_path / "code/made")  # as before: nothing came from elsewhere
    (tmp_path / "code/cloned").mkdir()
    Trust().ask_about(tmp_path / "code/cloned")
    with pytest.raises(NeedsTrust):
        generate(template, tmp_path / "code/cloned", {}, copy=refuse)
    assert not Trust().trusts(tmp_path / "code/cloned")  # asked about before that


@pytest.fixture
def elsewhere(tmp_path):
    """A template that is not trusted, in a folder of its own; projects are made in `code`, which is trusted."""
    source = tmp_path / "elsewhere"
    source.mkdir()
    (source / "copier.yml").write_text("name:\n  type: str\n  default: demo\n")
    (source / "a.txt").write_text("a")
    (tmp_path / "code").mkdir()
    Trust().trust(tmp_path / "code")
    return Template("Elsewhere", str(source), {}, False, False)


def test_an_older_answer_about_the_folder_is_not_for_what_the_template_puts_there(tmp_path, elsewhere):
    dest = tmp_path / "code/again"
    Trust().ask_about(dest)
    Trust().trust(dest)  # what it held then, gone since
    assert not Trust().trusts(generate(elsewhere, dest, {}).folder)


def test_another_one_refused_there_at_once_does_not_make_it_trusted(tmp_path, elsewhere):
    dest = tmp_path / "code/both"

    def copy(_source, folder, **_how):
        Trust().nothing_came(dest)  # the other one's
        Path(folder).mkdir(exist_ok=True)
        (Path(folder) / "a.txt").write_text("a")

    assert not Trust().trusts(generate(elsewhere, dest, {}, copy=copy).folder)
