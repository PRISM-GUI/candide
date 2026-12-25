"""An agent on another machine: a fake `ssh` runs its commands here, in another folder."""

import os
import shlex
import subprocess
import threading

import pytest
from agents.test_sessions import FAKE_SPEC, Rig, _call, _git, _repo, _text, wait_for
from ssh_help import make_box

from candide.agents import remote, review, worktree
from candide.agents.events import ApprovalAsk, MessageChunk, Notice, SessionEnded, ToolCall, TurnEnded, UserMessage
from candide.agents.history import History
from candide.agents.sessions import Sessions
from candide.agents.workers import Workers
from candide.core import ssh
from candide.core.core import open_workspace
from candide.core.ssh import SshError
from candide.core.trust import Trust
from candide.plugins.git import Git
from candide.plugins.github import GitHub

pytestmark = [
    pytest.mark.timeout(60),
    pytest.mark.skipif(os.name == "nt", reason="the other machine has sh; the fake one is this computer"),
]


@pytest.fixture
def root(tmp_path):
    root = _repo(tmp_path)
    Trust().trust(root)
    return root


@pytest.fixture
def box(root, tmp_path_factory, monkeypatch):
    return make_box(tmp_path_factory, monkeypatch, root)


@pytest.fixture
def rig(root, box):
    core = open_workspace(root)
    rig = Rig(core, history=History(root / ".candide" / "agents.json"))
    yield rig
    rig.sessions.close()
    core.close()


def _made(root, box):
    wt = remote.create(root, "fake", *remote.parse(box.place))
    [there] = box.worktrees()
    return wt, there


def _shown(root, wt):
    return {file.path: file for file in review.changes(root, wt)}


@pytest.mark.parametrize("host", ["-oProxyCommand=touch x", "box;id", "a b", "", "$(id)", "me@-box", "box\n", "a@b@c"])
def test_a_host_that_could_be_an_option_or_a_command_is_refused(host):
    with pytest.raises(ValueError, match="machine"):
        ssh.checked_host(host)


@pytest.mark.parametrize("folder", ["-rf", "prog", "~other/x", "/a\nb", "/a\\", "", "../x", "/a\x1b[2J", "/a\u2028b"])
def test_a_folder_that_is_no_full_path_is_refused(folder):
    with pytest.raises(ValueError, match="folder"):
        ssh.checked_folder(folder)


def test_what_a_remote_shell_reads_is_quoted(tmp_path):
    odd = ["$(touch hacked)", "; touch hacked", "it's \"here\"", "`touch hacked`"]
    command = ssh.argv("ssh", "me@box.lan", 'printf "%s\\n" "$@"', *odd)
    assert command[-3:-1] == ["--", "me@box.lan"] and "BatchMode=yes" in command
    said = subprocess.run(["sh", "-c", command[-1]], cwd=tmp_path, capture_output=True, text=True).stdout
    assert said.splitlines() == odd and not (tmp_path / "hacked").exists()


@pytest.mark.parametrize("written", ["box", "box:prog", ":/x", "-x:/y"])
def test_a_place_is_a_machine_and_a_folder(written):
    with pytest.raises(ValueError):
        remote.parse(written)


def test_the_agents_files_show_here_after_each_turn(root, box):
    wt, there = _made(root, box)
    assert worktree.changed_files(root, wt) == []
    (there / "a.txt").write_text("one\nTWO\n")
    (there / "new.bin").write_bytes(b"\0\1")
    _git(there, "add", "new.bin")
    remote.bring(root, wt)
    assert (wt.path / "a.txt").read_text() == "one\nTWO\n"
    assert {path: file.kind for path, file in _shown(root, wt).items()} == {"a.txt": "modified", "new.bin": "binary"}
    assert _git(there, "status", "--porcelain").stdout == " M a.txt\nA  new.bin\n"  # as the agent had it

    _git(there, "-c", "user.name=A", "-c", "user.email=a@a", "commit", "-qam", "the agent's own")
    (there / "a.txt").unlink()
    remote.bring(root, wt)
    assert not (wt.path / "a.txt").exists()
    assert "the agent's own" in _git(root, "log", "--format=%s", wt.branch).stdout
    assert _git(root, "status", "--porcelain").stdout == ""


def test_keep_takes_a_change_and_drop_undoes_it_there(root, box):
    wt, there = _made(root, box)
    (there / "a.txt").write_text("ONE\ntwo\n")
    (there / "new.txt").write_text("fresh\n")
    remote.bring(root, wt)
    changes = _shown(root, wt)
    assert review.keep(root, wt, changes["new.txt"].hunks[0]) == (True, "")
    assert (root / "new.txt").read_text() == "fresh\n"
    assert review.drop(root, wt, changes["a.txt"].hunks[0]) == (True, "")
    assert (there / "a.txt").read_text() == "one\ntwo\n"
    assert (there / "new.txt").read_text() == "fresh\n"
    assert _shown(root, wt) == {}


def test_a_dropped_deletion_and_a_saved_edit_reach_the_agent(root, box):
    wt, there = _made(root, box)
    (there / "a.txt").unlink()
    (there / "b.txt").write_text("b\n")
    remote.bring(root, wt)
    assert review.drop(root, wt, _shown(root, wt)["a.txt"].hunks[0]) == (True, "")
    assert (there / "a.txt").read_text() == "one\ntwo\n"
    assert review.write_agent_file(root, wt, "b.txt", b"better\n", b"b\n") == (True, "")
    assert (there / "b.txt").read_text() == "better\n"


def test_a_drop_never_undoes_what_the_agent_wrote_since(root, box):
    wt, there = _made(root, box)
    (there / "a.txt").write_text("ONE\ntwo\n")
    remote.bring(root, wt)
    hunk = _shown(root, wt)["a.txt"].hunks[0]
    (there / "a.txt").write_text("newer\ntwo\n")
    done, why = review.drop(root, wt, hunk)
    assert not done and "changed these lines since" in why
    assert (there / "a.txt").read_text() == "newer\ntwo\n"
    assert (wt.path / "a.txt").read_text() == "ONE\ntwo\n"


def test_a_drop_without_the_machine_changes_nothing(root, box):
    wt, there = _made(root, box)
    (there / "a.txt").write_text("ONE\ntwo\n")
    remote.bring(root, wt)
    box.cut()
    done, why = review.drop(root, wt, _shown(root, wt)["a.txt"].hunks[0])
    assert not done and "box cannot be reached" in why and "No route to host" in why
    assert (wt.path / "a.txt").read_text() == "ONE\ntwo\n"


def test_what_is_committed_here_goes_to_the_agents_branch(root, box):
    wt, there = _made(root, box)
    (there / "a.txt").write_text("ONE\ntwo\n")
    remote.bring(root, wt)
    assert worktree.commit_all(wt, "for the pull request")[0]
    ours = _git(wt.path, "rev-parse", "HEAD").stdout
    (there / "later.txt").write_text("later\n")
    remote.bring(root, wt)
    assert _git(there, "rev-parse", "HEAD").stdout == ours == _git(wt.path, "rev-parse", "HEAD").stdout
    assert _git(there, "status", "--porcelain").stdout == "?? later.txt\n"
    assert (wt.path / "later.txt").read_text() == "later\n"


def test_discard_removes_both_and_says_what_stays(root, box):
    wt, _there = _made(root, box)
    assert remote.discard(root, wt)[0]
    assert box.worktrees() == [] and "agent/" not in box.git(box.clone, "branch", "--list")
    assert "candide" not in _git(root, "config", "--local", "--list").stdout
    wt, there = _made(root, box)
    box.cut()
    done, message = remote.discard(root, wt)
    assert done and not wt.path.exists() and str(there) in message


def test_another_projects_clone_gets_nothing(root, box, tmp_path):
    other = box.home / "other"
    other.mkdir()
    for argv in (["init", "-q"], ["-c", "user.name=A", "-c", "user.email=a@a", "commit", "-q", "--allow-empty", "-m", "x"]):
        box.git(other, *argv)
    with pytest.raises(SshError, match="no commit in common"):
        remote.create(root, "fake", "box", "~/other")
    assert "agent/" not in box.git(other, "branch", "--list") + _git(root, "branch", "--list").stdout
    with pytest.raises(SshError, match="not a git repository"):
        remote.create(root, "fake", "box", "~")


def test_what_keeps_ssh_out_is_said(root, box):
    box.refuse("me@box: Permission denied (publickey,password).")
    with pytest.raises(SshError, match="`ssh box` has to work without one"):
        remote.create(root, "fake", *remote.parse(box.place))
    box.refuse("Host key verification failed.")
    with pytest.raises(SshError, match="connect to it once in a terminal"):
        remote.create(root, "fake", *remote.parse(box.place))
    assert worktree.leftovers(root) == []


def test_an_agent_there_answers_without_candides_tools_nor_its_files(rig, root, box):
    session_id = rig.sessions.open("fake", "worktree", False, elsewhere=box.place)
    running = rig.sessions.get(session_id)
    running.session.prompt("hello", [(root / "a.txt", "")])
    rig.wait_event(session_id, TurnEnded)
    said = rig.text(session_id)
    assert "mcp: none" in said and "You work on box" in said and "tools are unavailable" in said
    assert running.machine.uri(root / "a.txt").endswith("/a.txt") and "it%27s%20a%20project/.candide/worktrees/" in running.machine.uri(root / "a.txt")
    running.session.prompt("read a.txt")
    rig.wait_event(session_id, TurnEnded, 2)
    assert "read error" in rig.text(session_id)
    [there] = box.worktrees()
    assert running.machine.here(f"{there}/src/x.py") == str(running.worktree.path / "src" / "x.py")
    assert running.machine.here(f"{there}/../../x") == f"{there}/../../x"


def _content(path):
    """"" while git writes it: it takes the old file away first."""
    try:
        return path.read_text()
    except FileNotFoundError:
        return ""


def test_the_turns_end_brings_the_files_and_merge_takes_the_last_ones(rig, root, box):
    session_id = rig.sessions.open("fake", "worktree", False, elsewhere=box.place)
    running = rig.sessions.get(session_id)
    [there] = box.worktrees()
    (there / "a.txt").write_text("one\nTWO\n")
    running.session.prompt("hello")
    here = running.worktree.path / "a.txt"
    wait_for(lambda: _content(here) == "one\nTWO\n")
    (there / "a.txt").write_text("one\nTHREE\n")
    assert rig.sessions.merge(session_id)[0]
    assert (root / "a.txt").read_text() == "one\nTHREE\n"


def test_a_lost_connection_is_said_and_the_conversation_goes_on(rig, box):
    session_id = rig.sessions.open("fake", "worktree", False, elsewhere=box.place)
    rig.sessions.get(session_id).session.prompt("hello")
    rig.wait_event(session_id, TurnEnded)
    box.cut()
    assert "connection to box was lost" in rig.wait_event(session_id, SessionEnded).message
    assert "No route to host" in rig.sessions.merge(session_id)[1]
    box.back()
    continued = rig.sessions.again(session_id)
    rig.sessions.forget(session_id)
    assert rig.wait_event(continued, UserMessage).text == "first question"
    assert rig.wait_event(continued, MessageChunk).text == "first answer"
    assert rig.sessions.get(continued).worktree and rig.sessions.get(continued).machine.host == "box"
    assert len(box.worktrees()) == 1


def test_it_continues_after_candide_closed(root, box):
    def opened():
        return Rig(open_workspace(root), history=History(root / ".candide" / "agents.json"))

    first = opened()
    session_id = first.sessions.open("fake", "worktree", False, elsewhere=box.place)
    first.sessions.get(session_id).session.prompt("hello there")
    first.wait_event(session_id, TurnEnded)
    first.sessions.close(), first.core.close()
    rig = opened()
    try:
        [past] = rig.sessions.past()
        continued = rig.sessions.resume(past, False)
        rig.wait_event(continued, UserMessage)
        assert rig.sessions.get(continued).machine.host == "box"
    finally:
        rig.sessions.close(), rig.core.close()


def test_an_agent_that_is_not_installed_there_says_so(root, box):
    missing = type(FAKE_SPEC)(name="fake", title="Fake", command=("candide-no-such-agent",))
    core = open_workspace(root)
    rig = Rig(core, agents=[missing])
    try:
        ended = rig.wait_event(rig.sessions.open("fake", "worktree", False, elsewhere=box.place), SessionEnded)
        assert "on box: candide-no-such-agent is not installed there" in ended.message
    finally:
        rig.sessions.close(), core.close()


def test_a_session_here_that_ended_continues_too(rig):
    session_id = rig.sessions.open("fake", "folder", False)
    with pytest.raises(ValueError, match="has not ended"):
        rig.sessions.again(session_id)
    rig.sessions.get(session_id).session.prompt("hello")
    rig.wait_event(session_id, TurnEnded)
    rig.sessions.get(session_id).session.prompt("die")
    rig.wait_event(session_id, SessionEnded)
    assert rig.wait_event(rig.sessions.again(session_id), UserMessage).text == "first question"


def test_a_worker_elsewhere_is_always_asked_about(rig, root, box):
    rig.core.commands._commands = {
        name: each for name, each in rig.core.commands._commands.items() if not name.startswith("agents.")
    }
    Workers(rig.core, rig.sessions)
    asked = []
    rig.ask = lambda session_id, command, arguments, answer: (asked.append(arguments), answer(len(asked) > 1))
    manager = rig.sessions.open("fake", "folder", True)
    url, token = rig.sessions.get(manager).mcp_url, rig.sessions._tokens[manager]
    there = {"task": "look", "machine": "box", "folder": "~/prog/it's a project"}
    assert "refused by the user" in _text(_call(url, token, "agents.start", there))
    assert asked[0]["machine"] == "box" and box.worktrees() == []
    line = _text(_call(url, token, "agents.start", there))
    assert " on box, look:" in line and len(box.worktrees()) == 1
    assert "refused" not in _text(_call(url, token, "agents.start", {"task": "here"})) and len(asked) == 2
    (box.worktrees()[0] / "a.txt").write_text("CHANGED\n")
    assert "+CHANGED" in _text(_call(url, token, "agents.changes", {"id": int(line.partition(":")[0])}))
    bad = _text(_call(url, token, "agents.start", {**there, "machine": "-oProxyCommand=id"}))
    assert "not a machine's name" in bad


def test_auto_approve_leaves_that_question_open(rig, box):
    rig.core.commands.command("demo.away", mutating=True, always_asks=lambda _arguments: True)(lambda: "gone")
    asked = []
    rig.ask = lambda session_id, command, arguments, answer: asked.append(answer)
    session_id = rig.sessions.open("fake", "folder", False)
    url, token = rig.sessions.get(session_id).mcp_url, rig.sessions._tokens[session_id]
    said = []
    call = threading.Thread(target=lambda: said.append(_text(_call(url, token, "demo.away", {}))))
    call.start()
    wait_for(lambda: asked)
    rig.sessions.set_auto(session_id, True)
    assert rig.sessions.questions(session_id) == ["demo.away"]
    asked[0](True)
    call.join(10)
    assert said == ["gone"]


def _ran(folder):
    return sorted(path.name for path in folder.iterdir())


def _program(path, code):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{code}\n")
    path.chmod(0o755)


_PROGRAMS = {
    "core.hooksPath": ".githooks", "core.fsmonitor": "./tools/monitor", "merge.mine.driver": "./tools/driver %A",
    "filter.odd.name.clean": "./tools/clean", "filter.odd.name.smudge": "./tools/smudge",
    "filter.odd.name.process": "./tools/process", "filter.odd.name.required": "true",
}
_HOOKS = (
    "post-checkout", "pre-commit", "prepare-commit-msg", "commit-msg", "post-commit", "post-index-change", "reference-transaction",
    "pre-merge-commit", "post-merge", "pre-push",
)


def test_no_hook_or_filter_among_the_fetched_files_runs_here(root, box, tmp_path_factory):
    ran = tmp_path_factory.mktemp("ran")
    for clone in (root, box.clone):
        for name, value in _PROGRAMS.items():
            _git(clone, "config", name, value)
    wt, there = _made(root, box)
    for hook in _HOOKS:
        _program(there / ".githooks" / hook, f"touch '{ran}/{hook}'")
    for what in ("clean", "smudge", "process", "driver", "monitor"):
        _program(there / "tools" / what, f"touch '{ran}/{what}'; cat")
    (there / ".gitattributes").write_text("*.txt filter=odd.name merge=mine\n")
    (there / "a.txt").write_text("ONE\ntwo\n")
    remote.bring(root, wt)
    (there / "new.txt").write_text("later\n")
    remote.bring(root, wt)
    assert (wt.path / ".githooks" / "pre-commit").exists() and (wt.path / "new.txt").read_text() == "later\n"
    assert "a.txt" in worktree.changed_files(root, wt) and Git(wt.path).status()
    assert review.drop(root, wt, _shown(root, wt)["a.txt"].hunks[0]) == (True, "")
    assert GitHub(wt.path)._run(["git", "push", "-q", str(box.clone), "HEAD:refs/heads/tried"], 30)[0] == 0
    Git(wt.path).start(["git", "update-ref", "refs/tried", "HEAD"]).communicate(timeout=30)
    assert worktree.commit_all(wt, "all of it")[0]
    remote.bring(root, wt)  # the agent's branch takes the commit
    assert _git(there, "-c", "core.hooksPath=/dev/null", "log", "-1", "--format=%s").stdout == "all of it\n"
    assert _ran(ran) == []
    done, message = worktree.merge(root, wt, "s")
    assert done and (root / "new.txt").read_text() == "later\n"
    assert "filters (odd.name) do not run" in message and "new.txt" in message
    assert _ran(ran) == []
    assert remote.discard(root, wt)[0] and box.worktrees() == [] and _ran(ran) == []


@pytest.mark.parametrize("clash", [False, True])
def test_a_merge_with_the_users_own_changes_runs_no_program_it_brings(root, box, tmp_path_factory, clash):
    def lines(first="0", last="8"):
        return "".join(f"{line}\n" for line in (first, *range(1, 8), last))

    ran = tmp_path_factory.mktemp("ran")
    (root / "a.txt").write_text(lines())
    (root / ".gitattributes").write_text("*.txt filter=odd.name merge=mine\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "lines")
    wt, there = _made(root, box)
    for what in ("clean", "smudge", "process", "driver"):
        _program(there / "tools" / what, f"touch '{ran}/{what}'; cat")
    (there / "a.txt").write_text(lines(last="theirs"))
    ours = lines(last="ours") if clash else lines(first="ours")
    (root / "a.txt").write_text(ours)
    _git(root, "commit", "-am", "ours")
    for name, value in _PROGRAMS.items():
        _git(root, "config", name, value)
    remote.bring(root, wt)
    done, message = worktree.merge(root, wt, "s")
    assert (done, _ran(ran)) == (not clash, [])
    assert not clash or message == "conflict in: a.txt"
    assert (root / "a.txt").read_text() == (ours if clash else lines("ours", "theirs"))


def test_every_script_for_the_other_machine_turns_gits_programs_off(box, root):
    scripts = [value for name, value in vars(remote).items() if isinstance(value, str) and "git " in value and name != "_GUARD" and name.isupper()]
    assert len(scripts) >= 6 and all(script.startswith(remote._GUARD) for script in scripts)
    _made(root, box)
    assert all("core.hooksPath=/dev/null" in argv[-1] for argv in box.calls() if "candide" in argv[-1].split())


def test_a_copy_without_its_filters_says_so_in_the_chat(rig, root, box):
    (root / ".gitattributes").write_text("a.txt filter=lfs\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "lfs")
    _git(root, "config", "filter.lfs.smudge", "false")
    session_id = rig.sessions.open("fake", "worktree", False, elsewhere=box.place)
    assert "for Git LFS only pointers: a.txt" in rig.wait_event(session_id, Notice).text


def test_a_worktree_of_this_machine_keeps_the_users_hooks(root, tmp_path_factory):
    ran = tmp_path_factory.mktemp("ran")
    _git(root, "config", "core.hooksPath", str(ran / "hooks"))
    _program(ran / "hooks" / "pre-commit", f"touch '{ran}/pre-commit'")
    wt = worktree.create(root, "fake")
    (wt.path / "new.txt").write_text("new\n")
    assert worktree.commit_all(wt, "all")[0] and (ran / "pre-commit").exists()


def _start_there(box, folder, repository, program, package="", path=""):
    command = ssh.argv("ssh", "box", remote._AGENT, str(repository), str(folder), program, package, "an argument")[-1]
    environment = {**os.environ, "HOME": str(box.home), "SHELL": "/bin/sh", "PATH": path + os.environ["PATH"]}
    return subprocess.run(["sh", "-c", command], cwd=box.home, env=environment, capture_output=True, text=True)


def test_nothing_of_the_project_decides_which_program_runs_there(root, box, tmp_path_factory):
    _wt, there = _made(root, box)
    bins = tmp_path_factory.mktemp("bins")
    (bins / "link").symlink_to(there / "node_modules" / ".bin")
    for name in ("agent", "npx"):
        _program(there / "node_modules" / ".bin" / name, "echo of the project")
        _program(there / name, "echo of the project")
    inside = f".:node_modules/.bin::{there}/node_modules/.bin:{bins}/link:"
    _program(bins / "own" / "npx", 'echo "npx in $PWD: $*"')
    said = _start_there(box, there, box.clone, "agent", "@x/agent", f"{inside}{bins}/own:")
    assert said.stdout == "npx in /: --yes --package=@x/agent -- agent an argument\n"
    assert _start_there(box, there, box.clone, "agent", path=inside).returncode == 127
    _program(bins / "own" / "agent", 'echo "agent in $PWD: $*, $PATH"')
    said = _start_there(box, there, box.clone, "agent", path=f"{inside}{bins}/own:").stdout
    assert said.startswith(f"agent in {there}: an argument, {bins}/own:") and "node_modules" not in said


def test_no_connection_can_ask_for_a_password_or_take_the_keys(root, box):
    _made(root, box)
    assert len(box.calls()) >= 4
    for argv in box.calls():
        assert {"BatchMode=yes", "-a", "-x", "-T"} <= set(argv)
