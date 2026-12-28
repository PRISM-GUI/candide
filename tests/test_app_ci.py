"""CI runs in the GitHub panel, their tab and the Problems panel, with a fake GitHub."""

import prism
import pytest

from candide.plugins.github import GitHub
from candide.ui.github_window import KINDS
from candide.plugins.github_model import Job, Run
from git_help import git
from test_app_agents import _git, _on_logic_thread
from test_app_github import _rows, folder, github, window  # noqa: F401  (fixtures)

pytestmark = pytest.mark.timeout(60)
LOG = "linux\tTest\t2026-12-22T11:33:04.6Z a.txt:1:1: error: bad\nlinux\tTest\t2026-12-22T11:33:04.7Z ##[error]exit 1"


@pytest.fixture
def ci(github, folder, monkeypatch):  # noqa: F811
    import subprocess

    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=folder, capture_output=True, text=True).stdout.strip()
    fake = {"run": Run(5, "tests", "main", head, "first", "failing", "https://github.com/a/b/runs/5"), "rerun": []}
    fake["jobs"] = [Job(1, "mac", "passing", ()), Job(2, "linux", "failing", ("Test",)), Job(3, "win", "", ())]
    monkeypatch.setattr(GitHub, "runs", lambda hub: [fake["run"]])
    monkeypatch.setattr(GitHub, "jobs", lambda hub, run: fake["jobs"])
    monkeypatch.setattr(GitHub, "failure_log", lambda hub, job: LOG)
    monkeypatch.setattr(GitHub, "rerun_failed", lambda hub, run: (fake["rerun"].append(run) is None, ""))
    return fake


def _open(window, app, run):
    _on_logic_thread(window, app, lambda: window._github.ci.open(run))
    key = f"ci:{run.id}:{run.workflow}"
    app.wait_until(lambda: key in window._github.ci._facts, 10)
    return key, window._github.ci._tabs[key]


def test_a_failed_run_shows_its_log_and_its_errors_join_the_problems(ci, window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        window.gh_kind.value = KINDS.index("CI runs")
        app.wait_until(lambda: _rows(window) == [("first", "tests, main", "error")], 10)
        key, tab = _open(window, app, ci["run"])
        app.wait_until(lambda: "##[error]exit 1" in tab.document.text, 5)
        lines = tab.document.text.splitlines()
        assert lines[:4] == ["── linux ──", "a.txt:1:1: error: bad", "##[error]exit 1", ""]
        assert lines[5:] == ["✗ linux: Test", "– win", "✓ 1 passing", "a.txt:1: CI, linux: bad"]
        _on_logic_thread(window, app, lambda: window._open("a.txt"))
        app.wait_until(lambda: "CI, linux: bad" in window.problems_source.text(), 5)
        names = window.open_files.to_list()
        _on_logic_thread(window, app, lambda: window.open_files.erase(names.index(key)))
        app.wait_until(lambda: "CI" not in window.problems_source.text(), 5)


def test_an_error_on_a_file_changed_since_is_not_a_problem(ci, window, folder):  # noqa: F811
    (folder / "a.txt").write_text("new line\none\n")
    with prism.headless(window, timeout=30) as app:
        key, tab = _open(window, app, ci["run"])
        assert window._github.ci._facts[key] == {} and "bad (changed since)" in tab.document.text


def test_an_error_on_a_file_git_does_not_track_is_not_a_problem(ci, window, folder):  # noqa: F811
    git(folder, "rm", "--cached", "a.txt")
    with prism.headless(window, timeout=30) as app:
        key, tab = _open(window, app, ci["run"])
        assert window._github.ci._facts[key] == {} and "bad (changed since)" in tab.document.text


def test_an_agent_takes_a_failed_run_with_its_log(ci, window):  # noqa: F811
    with prism.headless(window, timeout=40) as app:
        _key, tab = _open(window, app, ci["run"])
        tab.fix.value += 1
        app.wait_until(lambda: window.ag_popup.open, 5)
        assert window.ag_issue.value == "To repair tests on main: first" and window.ag_place.value == "Its own copy"
        window.ag_agent.value = "Fake"
        window.ag_start.value += 1
        app.wait_until(lambda: window._agents._views, 20)
        (view,) = window._agents._views.values()
        app.wait_until(lambda: "a.txt:1:1: error: bad" in view.transcript.markdown(), 20)


def test_a_run_that_did_not_fail_is_not_given(ci, window):  # noqa: F811
    from dataclasses import replace

    ci["jobs"] = []
    with prism.headless(window, timeout=30) as app:
        _key, tab = _open(window, app, replace(ci["run"], state="passing"))
        tab.fix.value += 1
        app.wait_until(lambda: window.status.value == "This run did not fail", 5)
        assert window.ag_popup.open is False


def test_the_failed_jobs_run_again(ci, window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        key, tab = _open(window, app, ci["run"])
        ci["jobs"] = [Job(2, "linux", "pending", ())]
        _on_logic_thread(window, app, lambda: window._github.ci._rerun(key))
        app.wait_until(lambda: "… linux" in tab.document.text and window._github.ci._facts[key] == {}, 10)
        assert ci["rerun"] == [5]
