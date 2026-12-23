"""The manager agent's tools, with real sessions of the fake agent."""

import threading

import pytest
from agents.test_sessions import FAKE_SPEC, _git, _repo, wait_for

from candide.agents.events import Prompted
from candide.agents.sessions import Sessions
from candide.agents.workers import MAX_WORKERS, Workers
from candide.core.core import open_workspace
from candide.core.recent import RecentFolders
from candide.core.trust import Trust

pytestmark = pytest.mark.timeout(60)


class Team:
    """A project with the agents.* commands, over the fake agent."""

    def __init__(self, root):
        Trust().trust(root)
        self.root, self.events, self.asked = root, [], []
        self.core = open_workspace(root)
        self.sessions = Sessions(
            self.core, lambda id, event: self.events.append((id, event)), agents=[FAKE_SPEC]
        )
        self.core.commands._commands = {
            name: command for name, command in self.core.commands._commands.items() if not name.startswith("agents.")
        }
        self.workers = Workers(self.core, self.sessions)

    def run(self, name, **arguments):
        return self.core.commands.run(name, **arguments)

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
    assert "echo: " in team.run("agents.read", id=id) and "with care" in team.run("agents.read", id=id)
    assert (id, Prompted("say hello\nwith care")) in team.events  # the window shows it
    running = team.sessions.get(id)
    assert running.place == "worktree" and running.session.auto is False
    assert not any(info.name.startswith("agents.") for info in running.core.commands.list())  # no workers of its own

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
    ids = [_id(team.run("agents.start", task=f"task {n}")) for n in range(MAX_WORKERS)]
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
