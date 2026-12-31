"""The manager agent's tools, with real sessions of the fake agent."""

import dataclasses
import threading

import pytest
from agents.test_sessions import FAKE_SPEC, _git, _repo, wait_for

from candide.agents import review
from candide.agents.events import Led, MessageChunk, Prompted, Reported
from candide.agents.sessions import Sessions
from candide.agents.workers import Workers
from candide.core.commands import CALLER
from candide.core.core import open_workspace
from candide.core.recent import RecentFolders
from candide.core.trust import Trust

pytestmark = pytest.mark.timeout(60)
OTHER_SPEC = dataclasses.replace(FAKE_SPEC, name="other", title="Other")


class Team:
    """A project with the agents.* commands, over the fake agent."""

    def __init__(self, root):
        Trust().trust(root)
        self.root, self.events, self.asked = root, [], []
        self.core = open_workspace(root)
        self.sessions = Sessions(
            self.core, lambda id, event: self.events.append((id, event)), agents=[FAKE_SPEC, OTHER_SPEC]
        )
        self.core.commands._commands = {
            name: command for name, command in self.core.commands._commands.items() if not name.startswith("agents.")
        }
        self.workers = Workers(self.core, self.sessions)

    def run(self, name, **arguments):
        return self.core.commands.run(name, **arguments)

    def run_as(self, session, name, core=None, **arguments):
        """As the agent of that session asks it, through its tools."""
        before = CALLER.set(session)
        try:
            return (core or self.core).commands.run(name, **arguments)
        finally:
            CALLER.reset(before)

    def asks_always(self, session, **arguments):
        before = CALLER.set(session)
        try:
            return next(info for info in self.core.commands.list() if info.name == "agents.start").insists(arguments)
        finally:
            CALLER.reset(before)

    def close(self):
        self.sessions.close()
        self.core.close()


@pytest.fixture
def team(tmp_path):
    team = Team(_repo(tmp_path))
    yield team
    team.close()


def _id(line):
    return int(line.partition(":")[0])


def test_a_worker_gets_its_task_in_a_worktree_and_its_answer_is_read(team):
    line = team.run("agents.start", task="say hello\nwith care")
    id = _id(line)
    assert "[agent/fake-1]" in line and "say hello" in line
    assert team.run("agents.wait", ids=[id]).endswith("finished its turn")
    assert "with care" in team.run("agents.read", id=id)  # the fake echoes the prompt: its end, as the read keeps it
    assert ("say hello\nwith care", id) in [(event.text, of) for of, event in team.events if isinstance(event, Prompted)]  # the window shows it
    assert all(len(event.at) == 5 and event.at[2] == ":" for _, event in team.events if isinstance(event, Prompted))  # with its time
    running = team.sessions.get(id)
    assert running.place == "worktree" and running.session.auto is False
    assert any(info.name == "agents.start" for info in running.core.commands.list())  # for its sub-agents

    team.run("agents.send", id=id, text="again")
    team.run("agents.wait", ids=[id])
    assert "again" in team.run("agents.read", id=id) and "with care" not in team.run("agents.read", id=id)


def test_changes_show_committed_edited_and_new_files(team):
    id = _id(team.run("agents.start", task="work"))
    team.run("agents.wait", ids=[id])
    assert team.run("agents.changes", id=id) == "it changed nothing"
    where = team.sessions.get(id).worktree.path
    (where / "a.txt").write_text("one\nTWO\n")
    _git(where, "commit", "-am", "edit")
    (where / "new.txt").write_text("fresh\n")
    shown = team.run("agents.changes", id=id)
    assert shown.startswith("a.txt\nnew.txt\n") and "+TWO" in shown and "+fresh" in shown


def test_a_question_is_the_users_and_ends_no_wait(team):
    id = _id(team.run("agents.start", task="edit a file"))
    wait_for(lambda: team.sessions.questions(id))
    assert "waits for the user" in team.run("agents.wait", ids=[id], seconds=0.2)
    said = []
    waiting = threading.Thread(target=lambda: said.append(team.run("agents.wait", ids=[id], seconds=20)))
    waiting.start()
    session = team.sessions.get(id).session
    ask, allow = next(iter(session._pending_allow_once.items()))
    session.answer(ask, allow)
    waiting.join(15)
    assert said and said[0].endswith("finished its turn")


def test_only_workers_are_reached(team):
    mine = team.sessions.open("fake", "folder", False)
    for name, more in (("read", {}), ("send", {"text": "x"}), ("stop", {}), ("changes", {})):
        with pytest.raises(ValueError, match="no worker"):
            team.run(f"agents.{name}", id=mine, **more)
    with pytest.raises(ValueError, match="no worker"):
        team.run("agents.wait", ids=[mine])


def test_there_is_a_limit_and_a_stopped_worker_makes_room(team):
    ids = [_id(team.run("agents.start", task=f"task {n}")) for n in range(team.core.settings.current.agents_at_once)]
    with pytest.raises(RuntimeError, match="stop one"):
        team.run("agents.start", task="one more")
    assert "ended" in team.run("agents.stop", id=ids[0])
    assert team.sessions.get(ids[0]).worktree.path.is_dir()  # its work stays
    team.run("agents.start", task="one more")


def test_a_worker_works_in_this_project_only(team, tmp_path):
    """Other projects are the manager's (`candide --manager`)."""
    assert list(team.run("agents.choices")) == ["agents"]
    with pytest.raises(ValueError, match="project"):
        team.run("agents.start", task="work", project=str(tmp_path))


def test_a_session_of_the_user_in_another_project(team, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    other = _repo(other)
    with pytest.raises(PermissionError, match="not trusted"):
        team.sessions.open(FAKE_SPEC.name, "worktree", False, project=other)
    Trust().trust(other)
    RecentFolders().add(other)
    assert team.sessions.projects() == [team.root.resolve(), other.resolve()]
    id = team.sessions.open(FAKE_SPEC.name, "worktree", False, project=other)
    wt = team.sessions.get(id).worktree
    assert wt.path.is_relative_to(other.resolve())
    assert team.sessions.past() == []  # not one of this project's conversations
    (wt.path / "b.txt").write_text("b\n")
    done, message = team.sessions.merge(id)
    assert done, message
    assert (other / "b.txt").is_file() and not (team.root / "b.txt").exists()


def test_a_worker_the_user_closed_says_so(team):
    id = _id(team.run("agents.start", task="work"))
    team.sessions.forget(id)
    with pytest.raises(ValueError, match="closed"):
        team.run("agents.read", id=id)


def test_starting_and_prompting_ask_the_user(team):
    asking = {info.name for info in team.core.commands.list() if info.name.startswith("agents.") and info.mutating}
    assert asking == {"agents.start", "agents.send"}


def test_a_message_to_a_worker_that_works_goes_after_its_turn(team):
    id = _id(team.run("agents.start", task="edit a file"))
    wait_for(lambda: team.sessions.questions(id))
    assert "waits for the user" in team.run("agents.send", id=id, text="and then this")
    session = team.sessions.get(id).session
    ask, allow = next(iter(session._pending_allow_once.items()))
    team.sessions.choose(id, ask, allow)
    wait_for(lambda: "and then this" in team.run("agents.read", id=id))


def test_a_worker_starts_a_sub_agent_in_its_own_worktree(team):
    worker = _id(team.run("agents.start", task="lead"))
    team.run("agents.wait", ids=[worker])
    sub = _id(team.run_as(worker, "agents.start", core=team.sessions.get(worker).core, task="help"))
    assert team.sessions.get(sub).parent == worker
    assert (sub, Led(worker, "Fake", "from main")) in team.events  # the windows show it under its leader, from where
    assert team.run("agents.wait", ids=[sub]).endswith("finished its turn")
    assert team.sessions.get(sub).worktree.path != team.sessions.get(worker).worktree.path
    assert team.sessions.get(sub).root == team.sessions.get(worker).root  # the same project


def test_sub_agents_go_as_deep_as_the_settings_allow(team):
    worker = _id(team.run("agents.start", task="lead"))
    sub = _id(team.run_as(worker, "agents.start", task="help"))
    with pytest.raises(RuntimeError, match="2 levels deep"):
        team.run_as(sub, "agents.start", task="help more")
    team.core.settings.set("agent_levels", 3)
    deeper = _id(team.run_as(sub, "agents.start", task="help more"))
    assert team.sessions.get(deeper).parent == sub


def test_the_number_at_once_is_a_setting(team):
    team.core.settings.set("agents_at_once", 1)
    worker = _id(team.run("agents.start", task="lead"))
    with pytest.raises(RuntimeError, match="1 workers are running"):
        team.run_as(worker, "agents.start", task="help")


def test_stopping_an_agent_stops_its_sub_agents(team):
    worker = _id(team.run("agents.start", task="lead"))
    sub = _id(team.run_as(worker, "agents.start", task="help"))
    team.core.settings.set("agent_levels", 3)
    subsub = _id(team.run_as(sub, "agents.start", task="help more"))
    other = _id(team.run("agents.start", task="alone"))
    team.run("agents.stop", id=worker)
    wait_for(lambda: team.sessions.get(sub).ended and team.sessions.get(subsub).ended)
    assert team.sessions.get(sub).worktree.path.is_dir()  # its work stays for review
    assert not team.sessions.get(other).ended


def test_a_sub_agent_of_another_kind_is_asked_for_the_first_time(team):
    worker = _id(team.run("agents.start", task="lead"))
    assert not team.asks_always(worker, task="help")  # its own kind: as it allows itself
    assert team.asks_always(worker, task="help", agent="other")
    sub = _id(team.run_as(worker, "agents.start", task="help", agent="other"))  # the user allowed it
    assert team.sessions.get(sub).spec.name == "other"
    assert not team.asks_always(worker, task="help again", agent="other")
    assert team.asks_always(sub, task="help", agent="fake")  # each agent asks for itself
    assert not team.asks_always(None, task="help", agent="other")  # the user's own command


def _head(where):
    return _git(where, "rev-parse", "HEAD").stdout.strip()


def _state(where):
    """All that a start from it must leave as it is: files, index, branch, stashes."""
    return (_git(where, "status", "--porcelain", "-uall").stdout, _git(where, "diff", "--cached").stdout, _head(where),
            _git(where, "stash", "list").stdout, sorted(path.name for path in where.iterdir()))


def _leader_with_work(team):
    """A worker that committed b.txt, changed a.txt, made c.txt and removed d.txt without committing."""
    worker = _id(team.run("agents.start", task="lead"))
    team.run("agents.wait", ids=[worker])
    where = team.sessions.get(worker).worktree.path
    (where / "b.txt").write_text("committed\n")
    (where / "d.txt").write_text("to go\n")
    _git(where, "add", "-A")
    _git(where, "commit", "-m", "the leader's commit")
    (where / "a.txt").write_text("one\nTWO\n")
    (where / "c.txt").write_text("new\n")
    (where / "d.txt").unlink()
    return worker, where


def test_a_sub_agent_starts_from_the_project_by_default(team):
    worker, _where = _leader_with_work(team)
    line = team.run_as(worker, "agents.start", core=team.sessions.get(worker).core, task="help")
    sub = _id(line)
    assert line.endswith("It starts from main.")
    assert _head(team.sessions.get(sub).worktree.path) == _head(team.root)
    assert not (team.sessions.get(sub).worktree.path / "b.txt").exists()


def test_a_sub_agent_goes_on_with_its_leaders_work_which_stays_as_it_was(team):
    worker, where = _leader_with_work(team)
    before = _state(where)
    line = team.run_as(worker, "agents.start", core=team.sessions.get(worker).core, task="go on", base="leader")
    sub = _id(line)
    assert f"from the leader's work ({_head(where)[:7]}) and its uncommitted changes: a.txt, c.txt, d.txt." in line
    assert _state(where) == before  # its files, index, branch and stashes
    mine = team.sessions.get(sub).worktree.path
    assert _head(mine) == _head(where)
    assert (mine / "a.txt").read_text() == "one\nTWO\n" and (mine / "c.txt").read_text() == "new\n" and not (mine / "d.txt").exists()
    assert _git(mine, "status", "--porcelain").stdout.split("\n")[:3] == ["M  a.txt", "A  c.txt", "D  d.txt"]  # given, staged
    assert ("from the leader's work" in event.base for id, event in team.events if id == sub and isinstance(event, Led))
    assert team.run("agents.changes", id=sub) == "it changed nothing"  # against where it began
    (mine / "e.txt").write_text("its own\n")
    (mine / "a.txt").write_text("one\nTWO\nthree\n")
    assert team.run("agents.changes", id=sub).startswith("a.txt\ne.txt\n")
    reviewed = {file.path: file for file in review.changes(team.root, team.sessions.get(sub).worktree)}
    assert sorted(reviewed) == ["a.txt", "e.txt"]  # its own work, not the leader's it was given


def test_a_sub_agent_of_a_leader_with_nothing_uncommitted_starts_at_its_commit(team):
    worker = _id(team.run("agents.start", task="lead"))
    team.run("agents.wait", ids=[worker])
    where = team.sessions.get(worker).worktree.path
    line = team.run_as(worker, "agents.start", core=team.sessions.get(worker).core, task="go on", base="leader")
    assert line.endswith(f"It starts from the leader's work ({_head(where)[:7]}).")


def test_a_worker_starts_from_a_branch_tag_or_commit_and_is_reviewed_against_it(team):
    _git(team.root, "switch", "-c", "side")
    (team.root / "s.txt").write_text("side\n")
    _git(team.root, "add", "-A")
    _git(team.root, "commit", "-m", "side")
    side = _head(team.root)
    _git(team.root, "switch", "main")
    line = team.run("agents.start", task="on the side", base="side")
    id = _id(line)
    assert line.endswith(f"It starts from side ({side[:7]}).")
    assert _head(team.sessions.get(id).worktree.path) == side
    assert team.run("agents.changes", id=id) == "it changed nothing"  # not s.txt, which main lacks
    _git(team.root, "tag", "v1", "HEAD")
    assert _head(team.sessions.get(_id(team.run("agents.start", task="old", base="v1"))).worktree.path) == _head(team.root)


def test_an_unknown_or_odd_base_is_refused_with_why(team):
    with pytest.raises(ValueError, match="no branch, tag or commit 'nope'"):
        team.run("agents.start", task="x", base="nope")
    with pytest.raises(ValueError, match="is not a git ref"):
        team.run("agents.start", task="x", base="--upload-pack=evil")
    with pytest.raises(ValueError, match='base "leader" is for an agent'):
        team.run("agents.start", task="x", base="leader")
    assert team.sessions.running() == []


def test_a_discarded_worktree_forgets_where_it_began(team):
    from candide.agents import worktree

    id = _id(team.run("agents.start", task="x", base="main"))
    wt = team.sessions.get(id).worktree
    assert _git(team.root, "show-ref", f"{worktree.BASES}{wt.name}").returncode == 0
    team.run("agents.stop", id=id)
    assert worktree.discard(team.root, wt)[0]
    assert _git(team.root, "for-each-ref", worktree.BASES).stdout == ""


def test_an_agent_without_a_plan_says_where_it_is_and_the_window_is_told(team):
    from candide.agents.events import Reported

    id = _id(team.run("agents.start", task="work"))
    said = team.run_as(id, "agents.report_progress", step=2, total=5, activity="running the tests", state="blocked")
    assert said == "Told: step 2 of 5."
    assert (id, Reported(2, 5, "running the tests", "blocked")) in team.events


@pytest.mark.parametrize("arguments, why", [
    ({"step": 0, "total": 3}, "from 1 to the total"),
    ({"step": 4, "total": 3}, "from 1 to the total"),
    ({"step": 1, "total": 3, "state": "asleep"}, "working, waiting_user"),
])
def test_progress_said_wrong_is_refused_with_why(team, arguments, why):
    id = _id(team.run("agents.start", task="work"))
    with pytest.raises(ValueError, match=why):
        team.run_as(id, "agents.report_progress", **arguments)


def test_only_an_agent_reports_its_progress(team):
    with pytest.raises(ValueError, match="an agent"):
        team.run("agents.report_progress", step=1, total=2)


def test_a_long_answer_is_read_whole_and_a_long_activity_is_cut(team):
    id = _id(team.run("agents.start", task="say hello"))
    team.run("agents.wait", ids=[id])
    team.workers._event(id, MessageChunk("first words " + "x" * 5000))
    assert "first words" in team.run("agents.read", id=id)
    team.run_as(id, "agents.report_progress", step=1, total=2, activity="y" * 500)
    assert len(next(event for _id, event in team.events if isinstance(event, Reported)).activity) == 200


@pytest.mark.parametrize("ends", ["stop", "forget"])
def test_a_sub_agent_whose_leader_ended_while_it_started_ends_too(team, monkeypatch, ends):
    leader = _id(team.run("agents.start", task="lead"))
    team.run("agents.wait", ids=[leader])
    usual = team.sessions.open

    def open_slowly(*args, **more):
        id = usual(*args, **more)
        getattr(team.sessions, ends)(leader)
        wait_for(lambda: leader in team.workers._ends)
        return id

    monkeypatch.setattr(team.sessions, "open", open_slowly)
    said = team.run_as(leader, "agents.start", task="help")
    assert "did not start" in said
    assert all(running.ended for running in team.sessions.running())
