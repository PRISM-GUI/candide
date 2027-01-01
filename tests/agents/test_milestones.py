"""What moves a timeline by itself, and the reminder."""

from candide.agents.events import Milestone, Plan, Prompted, Reported, ToolCall, TurnEnded
from candide.agents.milestones import Quiet, commit_of, follow_runs
from candide.agents.progress import Progress, progress_line
from candide.agents.timeline import Commit, timeline_rows
from candide.core.commands import CALLER
from candide.core.output import Output


def _run(output, caller, title, summary, tone="muted"):
    before = CALLER.set(caller)
    try:
        run = output.start(title)
    finally:
        CALLER.reset(before)
    output.finish(run, summary, tone)


def test_the_runs_an_agent_started_are_its_milestones():
    output, told = Output(), []
    stop = follow_runs(output, lambda session, what: told.append((session, what)))
    _run(output, 7, "pytest tests", "failed (exit code 1) in 3.0 s", "error")
    _run(output, None, "ninja", "done in 1.0 s")  # the user's
    stop()
    _run(output, 7, "ninja", "done in 1.0 s")
    assert told == [(7, Milestone("pytest tests: failed (exit code 1) in 3.0 s", True))]


def test_a_commit_is_one_when_it_was_made():
    given = {"message": "fix the axis\n\nLong story"}
    assert commit_of("git.commit", given, (True, "")) == Milestone("Commit: fix the axis", is_commit=True)
    assert commit_of("git.commit", given, (False, "refused")) is None and commit_of("git.stage", {}, (True, "")) is None


def test_an_agent_without_a_word_still_moves():
    progress = Progress()
    for event, at in ((Prompted("go"), 0.0), (Reported(1, 5, "writes", "working"), 1.0), (Milestone("pytest: failed", True), 200.0), (Milestone("Commit: fix", is_commit=True), 300.0)):
        progress.apply(event, at)
    assert progress_line(progress, [], 300.0) == "0/5 · writes · 4 min · Commit: fix"
    commit, row = [row for row in timeline_rows(progress, set()) if row.key.startswith("done:")]
    assert commit.text == "Commit: fix"
    from_git = timeline_rows(progress, set(), commits=[Commit("abcdef0", "fix", 300.0)])  # as for an agent in a worktree
    assert [each.text for each in from_git if "fix" in each.text] == ["fix"]
    assert (row.text, row.labels, row.began) == ("pytest: failed", ("failed",), 200.0)
    progress.apply(TurnEnded("end_turn"), 400.0)
    assert "Commit" not in progress_line(progress, [], 400.0)


def test_a_quiet_agent_is_reminded_once_in_a_while():
    now = [0.0]
    quiet = Quiet(lambda: now[0])
    now[0] = 299.0
    quiet.heard(ToolCall("t", "Edit", "edit", "completed", (), ()))  # no word of its progress
    assert quiet.reminder() == ""
    now[0] = 420.0
    assert "7 min" in quiet.reminder() and quiet.reminder() == ""
    now[0] = 725.0
    assert "12 min" in quiet.reminder()
    quiet.heard(Plan((("a", "in_progress"),)))
    assert quiet.reminder() == ""
