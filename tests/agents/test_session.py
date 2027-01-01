import asyncio
import pathlib
import sys
import threading
import time

import pytest
from conftest import process_alive
from acp.schema import DeniedOutcome, PermissionOption, ToolCallUpdate

from candide.agents.events import (
    Diff,
    MessageChunk,
    Notice,
    OptionsChanged,
    PermissionAsk,
    PromptImage,
    SessionEnded,
    ToolCall,
    TurnEnded,
)
from candide.agents.preamble import GAINED
from candide.agents.session import AgentSession
from candide.core.agents import AgentSpec

pytestmark = pytest.mark.timeout(30)

FAKE_AGENT = pathlib.Path(__file__).with_name("fake_agent.py")


def wait_for(condition, seconds=10.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


def _pid_gone(process):
    return not process_alive(process.pid)


class Rig:
    def __init__(
        self, root, *, system_prompt=False, auto=False, mcp=None, preamble="", bare_preamble="", on_event=None, **session_kwargs
    ):
        self.root = root
        self.events = []
        spec = AgentSpec(
            name="claude" if system_prompt else "opencode",
            title="Claude Code" if system_prompt else "opencode",
            command=(sys.executable, str(FAKE_AGENT)),
            system_prompt=system_prompt,
        )

        def receive(event):
            self.events.append(event)
            if on_event is not None:
                on_event(self.session, event)

        self.session = AgentSession(
            spec,
            root,
            receive,
            auto=auto,
            mcp=mcp,
            preamble=preamble,
            bare_preamble=bare_preamble,
            **session_kwargs,
        )

    def text(self):
        return "".join(event.text for event in self.events if isinstance(event, MessageChunk))

    def wait_for(self, kind, count=1, seconds=10.0):
        def found():
            matches = [event for event in self.events if isinstance(event, kind)]
            return matches[count - 1] if len(matches) >= count else None

        wait_for(lambda: found() is not None, seconds)
        return found()


@pytest.fixture
def make_rig(tmp_path):
    made = []

    def make(**kwargs):
        rig = Rig(tmp_path, **kwargs)
        made.append(rig)
        rig.session.start()
        return rig

    yield make
    for rig in made:
        rig.session.stop()


@pytest.fixture
def rig(make_rig):
    return make_rig()


@pytest.fixture
def rig_auto(make_rig):
    return make_rig(auto=True)


@pytest.fixture
def rig_with_mcp(make_rig):
    return make_rig(
        system_prompt=True,
        preamble="PREAMBLE",
        mcp=("http://127.0.0.1:1234", "secret-token"),
    )


def test_prompt_streams_the_reply_and_ends_the_turn(rig):
    rig.session.prompt("hello")
    rig.wait_for(TurnEnded)
    assert "echo: hello" in rig.text()


def test_the_agent_runs_with_the_program_its_adapter_is_given(make_rig, monkeypatch):
    monkeypatch.setattr("candide.agents.session.cli_environment", lambda spec, outside: {"CLAUDE_CODE_EXECUTABLE": "/their/claude"})
    rig = make_rig()
    rig.session.prompt("which cli")
    rig.wait_for(TurnEnded)
    assert "cli: /their/claude" in rig.text()


def test_noisy_stderr_does_not_hang_the_turn(rig):
    rig.session.prompt("noisy")
    rig.wait_for(TurnEnded)
    assert "echo: noisy" in rig.text()


def test_stderr_lines_are_capped(rig):
    rig.session.prompt("noisy")
    rig.wait_for(TurnEnded)
    # The line is remembered once its last byte is read: four megabytes take a while to come through the pipe.
    wait_for(lambda: list(rig.session._stderr))
    assert all(len(line) <= 500 for line in rig.session._stderr)


def test_stderr_keeps_multibyte_characters_whole(rig):
    rig.session.prompt("unicode")
    ended = rig.wait_for(SessionEnded)
    assert "éé" in ended.message
    assert "\ufffd" not in ended.message


def test_mcp_and_preamble_reach_the_agent(rig_with_mcp):
    rig_with_mcp.session.prompt("hello")
    rig_with_mcp.wait_for(TurnEnded)
    text = rig_with_mcp.text()
    assert "mcp: http://127.0.0.1:" in text and "system: PREAMBLE" in text


def test_preamble_goes_in_the_first_prompt_without_system_prompt(make_rig):
    rig = make_rig(preamble="PREAMBLE")
    rig.session.prompt("hello")
    rig.wait_for(TurnEnded)
    assert "PREAMBLE" in rig.text() and "hello" in rig.text()
    rig.session.prompt("again")
    rig.wait_for(TurnEnded, count=2)
    assert rig.text().count("PREAMBLE") == 1


def test_what_the_project_gained_is_said_with_the_next_message(make_rig):
    said = ["", f"{GAINED} ## fpga", ""]
    rig = make_rig(news=lambda: said.pop(0))
    for count, text in enumerate(("hello", "simulate it", "again"), start=1):
        rig.session.prompt(text)
        rig.wait_for(TurnEnded, count=count)
    assert rig.text().count("## fpga") == 1
    assert rig.text().index("hello") < rig.text().index("## fpga") < rig.text().index("simulate it") < rig.text().index("again")


def test_an_agent_without_candides_tools_hears_nothing_of_new_ones(make_rig, monkeypatch):
    monkeypatch.setenv("FAKE_NO_HTTP", "1")
    rig = make_rig(mcp=("http://127.0.0.1:1234", "secret-token"), news=lambda: "## fpga")
    rig.session.prompt("hello")
    rig.wait_for(TurnEnded)
    assert "fpga" not in rig.text()


def test_no_http_mcp_gives_a_notice(make_rig, monkeypatch):
    monkeypatch.setenv("FAKE_NO_HTTP", "1")
    rig = make_rig(mcp=("http://127.0.0.1:1234", "secret-token"))
    notice = rig.wait_for(Notice)
    assert "no HTTP MCP" in notice.text


def test_an_agent_without_http_mcp_gets_the_bare_preamble(make_rig, monkeypatch):
    monkeypatch.setenv("FAKE_NO_HTTP", "1")
    rig = make_rig(
        mcp=("http://127.0.0.1:1234", "secret-token"),
        preamble="TOOLS git.status",
        bare_preamble="NO TOOLS",
    )
    rig.session.prompt("hello")
    rig.wait_for(TurnEnded)
    assert "NO TOOLS" in rig.text() and "git.status" not in rig.text()


def test_permission_waits_for_the_answer(rig):
    rig.session.prompt("edit")
    ask = rig.wait_for(PermissionAsk)
    assert not ask.auto
    rig.session.answer(ask.id, "reject")
    rig.wait_for(TurnEnded)
    assert "chose: reject" in rig.text()


def test_a_question_without_a_title_takes_its_tool_calls(rig):
    """Mistral Vibe names the tool in the call only."""
    options = [PermissionOption(option_id="allow", name="Allow", kind="allow_once")]
    rig.session.prompt("edit")
    first = rig.wait_for(PermissionAsk)
    asked = asyncio.run_coroutine_threadsafe(
        rig.session._permission(ToolCallUpdate(tool_call_id="call-1"), options), rig.session._loop
    )
    second = rig.wait_for(PermissionAsk, 2)
    assert second.title == "Edit a.txt"
    rig.session.answer(second.id, "allow")
    asked.result(5)
    rig.session.answer(first.id, "reject")
    rig.wait_for(TurnEnded)


def test_auto_answers_allow_once_and_still_reports(rig_auto):
    rig_auto.session.prompt("edit")
    ask = rig_auto.wait_for(PermissionAsk)
    assert ask.auto is True
    assert ask.chosen == "allow"
    assert ("allow", "Allow once", "allow_once") in ask.options
    rig_auto.wait_for(TurnEnded)
    assert "chose: allow" in rig_auto.text()


def test_auto_without_allow_once_falls_back_to_asking(make_rig):
    rig = make_rig(auto=True)
    rig.session.prompt("edit no-allow")
    ask = rig.wait_for(PermissionAsk)
    assert not ask.auto
    rig.session.answer(ask.id, "reject")
    rig.wait_for(TurnEnded)
    assert "chose: reject" in rig.text()


def test_turning_auto_on_answers_a_pending_ask(make_rig):
    rig = make_rig()
    rig.session.prompt("edit")
    ask = rig.wait_for(PermissionAsk)
    assert not ask.auto
    rig.session.auto = True
    rig.wait_for(PermissionAsk, count=2)
    updated = [event for event in rig.events if isinstance(event, PermissionAsk)][1]
    assert updated.id == ask.id and updated.auto is True and updated.chosen == "allow"
    rig.wait_for(TurnEnded)
    assert "chose: allow" in rig.text()


def test_tool_call_carries_its_diff(rig):
    rig.session.prompt("edit")
    call = rig.wait_for(ToolCall)
    assert call.kind == "edit" and call.diffs == (Diff("a.txt", "x", "y"),)


def test_cancel_answers_pending_asks_and_ends_the_turn(rig):
    rig.session.prompt("edit")
    rig.wait_for(PermissionAsk)
    rig.session.cancel()
    rig.wait_for(TurnEnded)
    assert "chose: cancelled" in rig.text()


def test_turn_ended_handler_can_start_the_next_prompt(make_rig):
    sent = []

    def next_prompt(session, event):
        if isinstance(event, TurnEnded) and not sent:
            sent.append(event)
            session.prompt("second")

    rig = make_rig(on_event=next_prompt)
    rig.session.prompt("first")
    rig.wait_for(TurnEnded, count=2)
    assert "echo: second" in rig.text()


def test_prompt_error_is_a_failed_turn_not_a_dead_agent(rig):
    rig.session.prompt("fail")
    notice = rig.wait_for(Notice)
    ended = rig.wait_for(TurnEnded)
    assert "prompt failed" in notice.text
    assert ended.stop_reason == "error"
    rig.session.prompt("hello")
    rig.wait_for(TurnEnded, count=2)
    assert "echo: hello" in rig.text()


def test_prompt_on_an_ended_session_raises(make_rig, monkeypatch):
    monkeypatch.setenv("FAKE_FAIL_INIT", "1")
    rig = make_rig()
    rig.wait_for(SessionEnded)
    with pytest.raises(RuntimeError):
        rig.session.prompt("hello")


def test_read_text_file_only_serves_files_inside_the_cwd(make_rig, tmp_path):
    rig = make_rig()
    rig.session.prompt("read /etc/hostname")
    rig.wait_for(TurnEnded)
    assert "read ok:" not in rig.text() and "read error:" in rig.text()
    (tmp_path / "a.txt").write_text("one\ntwo\nthree\n", newline="\n")
    rig.session.prompt("read a.txt lines 2 2")
    rig.wait_for(TurnEnded, count=2)
    assert "read ok: two\nthree\n" in rig.text()


def test_read_text_file_counts_lines_on_newlines_only(make_rig, tmp_path):
    (tmp_path / "a.txt").write_text("one\rtwo\nthree\n", newline="\n")
    rig = make_rig()
    rig.session.prompt("read a.txt lines 1 1")
    rig.wait_for(TurnEnded)
    assert "read ok: one\rtwo\n" in rig.text()


def _write(rig, what, count=1):
    rig.session.prompt(f"write {what}")
    rig.wait_for(TurnEnded, count=count)
    return rig.text()


def test_write_text_file_writes_a_file_and_the_folders_it_needs(make_rig, tmp_path):
    rig = make_rig()
    assert "write ok" in _write(rig, "new/deep/a.txt hello")
    assert (tmp_path / "new/deep/a.txt").read_text() == "hello\n"


def test_write_text_file_keeps_the_line_endings(make_rig, tmp_path):
    (tmp_path / "a.txt").write_bytes(b"one\r\n")
    _write(make_rig(), "a.txt two")
    assert (tmp_path / "a.txt").read_bytes() == b"two\r\n"


def test_write_text_file_stays_in_the_folder_and_out_of_git(make_rig, tmp_path):
    root, outside = tmp_path, tmp_path.parent / "outside.txt"
    (root / ".git/hooks").mkdir(parents=True)
    (root / "link.txt").symlink_to(outside)
    rig = make_rig()
    for count, path in enumerate((outside, "../outside.txt", "link.txt", ".git/hooks/pre-commit", "sub/.GIT/config", r"\\host\share.txt"), 1):
        said = _write(rig, f"{path} hello", count)
        assert said.count("write error:") == count and "write ok" not in said
    assert not outside.exists()
    assert list((root / ".git/hooks").iterdir()) == [] and not (root / "sub").exists()
    assert not list(root.glob("*host*"))  # what names another computer is no file here


def test_write_text_file_stays_out_of_a_git_folder_that_is_a_link(make_rig, tmp_path):
    (tmp_path / "store/hooks").mkdir(parents=True)
    (tmp_path / ".git").symlink_to(tmp_path / "store")
    rig = make_rig()
    for count, path in enumerate((".git/hooks/pre-commit", "store/hooks/pre-commit"), 1):
        assert _write(rig, f"{path} hello", count).count("write error:") == count
    assert list((tmp_path / "store/hooks").iterdir()) == []


def test_write_text_file_says_why_it_failed(make_rig, tmp_path):
    (tmp_path / "folder").mkdir()
    assert "write error: Cannot write folder" in _write(make_rig(), "folder hello")


def test_a_write_over_unsaved_edits_tells_what_the_agent_had_read(make_rig, tmp_path):
    asked = []

    def write(path, text, seen):
        asked.append((path.name, text, seen))
        return seen is not None

    rig = make_rig(read_file=lambda path: "typed\n", write_file=write)
    assert "write error: a.txt changed since you read it" in _write(rig, "a.txt mine")
    rig.session.prompt("read a.txt")
    rig.wait_for(TurnEnded, count=2)
    assert _write(rig, "a.txt mine", 3).count("write ok") == 1
    assert _write(rig, "a.txt again", 4).count("write ok") == 2
    assert asked == [
        ("a.txt", "mine\n", None), ("a.txt", "mine\n", "typed\n"), ("a.txt", "again\n", "mine\n")
    ]
    assert not (tmp_path / "a.txt").exists()  # the window's to write


def test_permission_after_session_ended_is_denied_at_once(rig):
    rig.session.prompt("die")
    rig.wait_for(SessionEnded)
    tool_call = ToolCallUpdate(tool_call_id="late", title="Late")
    options = [PermissionOption(option_id="allow", name="Allow", kind="allow_once")]
    response = asyncio.run_coroutine_threadsafe(
        rig.session._permission(tool_call, options), rig.session._loop
    ).result(5)
    assert isinstance(response.outcome, DeniedOutcome)
    assert rig.session._pending == {}


def test_stop_from_inside_on_event_shuts_down(make_rig):
    processes = []

    def react(session, event):
        if isinstance(event, PermissionAsk):
            processes.append(session._process)
            session.stop()

    rig = make_rig(on_event=react)
    rig.session.prompt("edit")
    ended = rig.wait_for(SessionEnded)
    assert ended.message
    wait_for(lambda: processes and processes[0].returncode is not None)


def test_a_session_that_stopped_itself_is_not_waited_for(make_rig):
    """Stopped again from another thread while its loop has ended and is not closed yet."""
    ending = threading.Event()

    def react(session, event):
        if isinstance(event, PermissionAsk):
            loop, close = session._loop, session._loop.close

            def slow_close():
                ending.set()
                time.sleep(0.5)
                close()

            loop.close = slow_close
            session.stop()

    rig = make_rig(on_event=react)
    rig.session.prompt("edit")
    assert ending.wait(10)
    started = time.monotonic()
    rig.session.stop()
    assert time.monotonic() - started < 5
    assert rig.session._loop is None


def test_stop_does_not_wait_for_a_slow_start(make_rig, monkeypatch):
    monkeypatch.setenv("FAKE_SLOW_INIT", "20")
    rig = make_rig()
    wait_for(lambda: rig.session._process is not None)
    process = rig.session._process
    started = time.monotonic()
    rig.session.stop()
    assert time.monotonic() - started < 6
    assert process.returncode is not None


def test_stop_kills_an_agent_that_ignores_eof(make_rig, monkeypatch):
    monkeypatch.setenv("FAKE_IGNORE_EOF", "1")
    rig = make_rig()
    rig.session.prompt("edit")
    rig.wait_for(PermissionAsk)
    process = rig.session._process
    rig.session.stop()
    wait_for(lambda: process.returncode is not None and _pid_gone(process), 10)


def test_stop_does_not_attach_stderr_tail(rig):
    rig.session.prompt("edit warn")
    rig.wait_for(PermissionAsk)
    wait_for(lambda: list(rig.session._stderr))
    rig.session.stop()
    ended = rig.wait_for(SessionEnded)
    assert "agent warning" not in ended.message


def test_agent_exit_mid_turn_ends_the_session(rig):
    rig.session.prompt("die")
    ended = rig.wait_for(SessionEnded)
    assert "exit" in ended.message.lower()
    rig.session.answer(1, None)


def test_agent_error_on_initialize_shows_its_message(make_rig, monkeypatch):
    monkeypatch.setenv("FAKE_FAIL_INIT", "1")
    rig = make_rig()
    ended = rig.wait_for(SessionEnded)
    assert ended.message.count("please log in") >= 2


def test_stop_denies_a_pending_ask_and_ends_the_process(rig):
    rig.session.prompt("edit")
    ask = rig.wait_for(PermissionAsk)
    assert not ask.auto
    process = rig.session._process
    rig.session.stop()
    rig.session.stop()
    ended = rig.wait_for(SessionEnded)
    assert ended.message
    wait_for(lambda: process.returncode is not None)
    assert process.returncode is not None
    rig.session.answer(ask.id, None)


def _log_unhandled(error):
    import logging

    try:
        raise error
    except Exception as caught:
        logging.getLogger("acp.connection").error(
            "Unhandled error while handling notification method=%s", "auth/status_update",
            exc_info=caught,
        )


def test_the_sdks_method_not_found_notification_noise_is_dropped(caplog):
    import acp

    with caplog.at_level("ERROR", logger="acp.connection"):
        _log_unhandled(acp.RequestError.method_not_found("auth/status_update"))
        _log_unhandled(RuntimeError("a real problem"))

    assert "a real problem" in caplog.text
    assert "Method not found" not in caplog.text


def test_windows_kills_the_whole_tree_of_an_agent_that_ignores_stdin_close(make_rig, monkeypatch):
    monkeypatch.setenv("FAKE_IGNORE_EOF", "1")
    killed = []
    rig = make_rig(is_windows=lambda: True, kill_tree=killed.append)
    rig.session.prompt("edit")
    rig.wait_for(PermissionAsk)
    pid = rig.session._process.pid
    rig.session.stop()

    assert killed == [pid]


def test_windows_leaves_an_agent_that_exits_on_stdin_close_alone(make_rig):
    killed = []
    rig = make_rig(is_windows=lambda: True, kill_tree=killed.append)
    rig.session.prompt("hello")
    rig.wait_for(TurnEnded)
    rig.session.stop()

    assert killed == []


def test_other_platforms_never_kill_a_tree(make_rig, monkeypatch):
    monkeypatch.setenv("FAKE_IGNORE_EOF", "1")
    killed = []
    rig = make_rig(is_windows=lambda: False, kill_tree=killed.append)
    rig.session.prompt("edit")
    rig.wait_for(PermissionAsk)
    rig.session.stop()

    assert killed == []


def test_a_new_session_takes_the_preferred_options_the_agent_still_offers(make_rig):
    rig = make_rig(preferred={"model": "gone", "thought_level": "high"})
    rig.wait_for(OptionsChanged)
    (shown,) = [event for event in rig.events if isinstance(event, OptionsChanged)]
    assert {option.id: option.value for option in shown.options}["effort"] == "high"
    assert {option.id: option.value for option in shown.options}["model"] == "opus"


def test_an_option_is_told_once_the_agent_took_it(make_rig):
    picked = []
    rig = make_rig(on_picked=lambda *pick: picked.append(pick))
    rig.wait_for(OptionsChanged)
    rig.session.set_option("model", "broken")
    rig.session.set_option("model", "haiku")
    wait_for(lambda: picked)
    assert picked == [("model", "haiku")]


def test_a_picture_goes_with_the_prompt(rig):
    rig.session.prompt("what is this", images=[PromptImage("image/png", b"\x89PNG")])
    rig.wait_for(TurnEnded)
    assert "picture: image/png iVBORw==" in rig.text()
    assert rig.session.takes_images is True


def test_an_agent_that_takes_no_picture_gets_the_text_alone(make_rig, monkeypatch):
    monkeypatch.setenv("FAKE_NO_IMAGE", "1")
    rig = make_rig()
    rig.session.prompt("what is this", images=[PromptImage("image/png", b"\x89PNG")])
    rig.wait_for(TurnEnded)
    assert "echo: what is this" in rig.text() and "picture:" not in rig.text()
    assert "takes no pictures" in rig.wait_for(Notice).text


def test_a_shell_command_comes_with_what_it_is_for_and_what_it_printed():
    from acp.schema import ContentToolCallContent, TextContentBlock, ToolCallProgress, ToolCallStart

    from candide.agents.session import _tool_call

    state = {}
    started = _tool_call(state, ToolCallStart(
        tool_call_id="c1", title="ls -la", kind="execute", status="pending",
        raw_input={"command": "ls -la", "description": "List the files"},
    ))
    assert (started.command, started.description, started.output) == ("ls -la", "List the files", "")
    printed = ContentToolCallContent(type="content", content=TextContentBlock(type="text", text="```console\na\nb\n```"))
    done = _tool_call(state, ToolCallProgress(tool_call_id="c1", status="completed", content=[printed]))
    assert (done.command, done.description, done.output) == ("ls -la", "List the files", "a\nb")


def test_only_a_command_has_a_command_and_much_output_keeps_its_end():
    from acp.schema import ContentToolCallContent, TextContentBlock, ToolCallStart

    from candide.agents import session
    from candide.agents.session import _tool_call

    read = _tool_call({}, ToolCallStart(tool_call_id="r", title="Read a", kind="read", status="pending", raw_input={"command": "x"}))
    assert read.command == ""
    listed = _tool_call({}, ToolCallStart(tool_call_id="l", title="x", kind="execute", status="pending", raw_input={"command": ["git", "log"]}))
    assert listed.command == "git log"
    much = "x" * (session._MOST_OUTPUT + 10) + "END"
    printed = ContentToolCallContent(type="content", content=TextContentBlock(type="text", text=much))
    long = _tool_call({}, ToolCallStart(tool_call_id="m", title="y", kind="execute", status="completed", raw_input={"command": "y"}, content=[printed]))
    assert long.output.endswith("END") and long.output.startswith("…") and len(long.output) == session._MOST_OUTPUT + 1


def test_a_command_given_as_its_words_shows_as_a_shell_would_read_it():
    from candide.agents.session import _command_of

    assert _command_of(["git", "commit", "-m", "fix a bug"]) == "git commit -m 'fix a bug'"
    assert _command_of("make -j8") == "make -j8"
