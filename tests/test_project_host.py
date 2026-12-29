"""Windows one after the other on one project, with the real `prism.run`, in a process of its own."""

import os
import pathlib
import subprocess
import sys
import textwrap

import pytest

FAKE_AGENT = pathlib.Path(__file__).parent / "agents" / "fake_agent.py"

_SCRIPT = """
import pathlib, sys, threading, time
import prism
from candide.agents.conversation import Waiting
from candide.core import herdr
from candide.core.agents import AgentSpec
from candide.core.core import open_workspace
from candide.core.trust import Trust
import candide.agents.sessions, candide.ui.agents_window
from candide.ui.project_host import ProjectHost

herdr.program = lambda: None
prism.has_syntax = False
spec = AgentSpec(name="fake", title="Fake", command=(sys.executable, {agent!r}))
candide.agents.sessions.load_agents = candide.ui.agents_window.load_agents = lambda: [spec]
root = pathlib.Path({root!r})
Trust().trust(root)
core = open_workspace(root)
host = ProjectHost(core)
windows = []

def until(done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)

def shown(file=None):
    host.show(file)
    until(lambda: core.window is not None and core.window not in windows and core.window._logic_thread)
    windows.append(core.window)
    return core.window

def closed():
    prism.quit()
    until(lambda: core.window is None and host._window is None)

def post(window, call):
    window._post(call)

def drive():
    try:
        story()
        print("STORY OK", flush=True)
    finally:
        host.quit()

{story}

threading.Thread(target=drive).start()
host.run()
print("RUN OVER", core._closed, flush=True)
"""


def _run(tmp_path, story):
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.txt").write_text("one\n")
    script = tmp_path / "script.py"
    script.write_text(_SCRIPT.format(agent=str(FAKE_AGENT), root=str(root), story=textwrap.dedent(story)))
    env = os.environ | {"SDL_VIDEODRIVER": "offscreen"}
    done = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True, timeout=100)
    assert done.returncode == 0 and "STORY OK" in done.stdout and "RUN OVER True" in done.stdout, done.stdout + done.stderr
    return done.stdout


@pytest.mark.timeout(120)
def test_an_agent_works_through_three_windows(tmp_path):
    _run(tmp_path, """
        def story():
            id = core.agents.open("fake", "folder", False)
            until(lambda: core.agents.get(id).session._process is not None)
            pid = core.agents.get(id).session._process.pid
            core.agents.submit(id, Waiting("before any window"))
            until(lambda: not core.agents.is_busy(id))

            window = shown()
            until(lambda: window.ag_transcript.text.count("before any window") == 2)  # asked, and echoed
            post(window, lambda: window._agents.submit("typed in window 1"))
            until(lambda: "echo: typed in window 1" in window.ag_transcript.text)
            closed()

            core.agents.submit(id, Waiting("edit"))
            until(lambda: core.agents.questions(id))
            window = shown()
            until(lambda: window.ag_ask_has.value)
            post(window, lambda: window._agents._answer_pending(0))
            until(lambda: not core.agents.is_busy(id))
            closed()

            window = shown()
            until(lambda: "typed in window 1" in window.ag_transcript.text and "chose" in window.ag_transcript.text)
            assert not window.ag_ask_has.value
            assert core.agents.get(id).session._process.pid == pid and not core.agents.get(id).ended
    """)


@pytest.mark.timeout(120)
def test_showing_twice_opens_one_window_and_a_file_in_it(tmp_path):
    _run(tmp_path, """
        def story():
            window = shown()
            host.show(root / "a.txt")
            until(lambda: window.current_path == "a.txt")
            assert core.window is window
    """)


@pytest.mark.timeout(120)
def test_showing_while_the_window_closes_opens_the_next(tmp_path):
    _run(tmp_path, """
        def story():
            for _ in range(3):
                first = shown()
                first._post(lambda: (first._quitting._quit_without(), host.show(root / "a.txt"), host._take()))  # taken in its last moment
                until(lambda: (now := core.window) not in (None, first) and now.current_path == "a.txt" and now._logic_thread)
                windows.append(core.window)
                closed()
    """)


@pytest.mark.timeout(120)
def test_quitting_with_no_window(tmp_path):
    _run(tmp_path, """
        def story():
            time.sleep(0.2)
    """)
