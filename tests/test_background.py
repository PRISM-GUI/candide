"""Candide's processes on one folder: real ones, on SDL's offscreen driver."""

import os
import pathlib
import signal
import subprocess
import sys
import textwrap
import threading
import time

import pytest

from candide.__main__ import _claim_or_show
from candide.agents.door import Client, Door, DoorError
from candide.core.registry import claim, entries
from candide.core.trust import Trust

pytestmark = pytest.mark.timeout(120)


def _candide(*args, **more):
    env = os.environ | {"SDL_VIDEODRIVER": "offscreen"}
    return subprocess.Popen(
        [sys.executable, "-m", "candide", *map(str, args)],
        env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **more,
    )


def _until(done, seconds=30):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.05)


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "a.txt").write_text("one\n")
    return folder


def test_a_folder_open_in_a_window_is_said_so(folder):
    first = _candide(folder)
    second = None
    try:
        _until(lambda: [entry.pid for entry in entries()] == [first.pid])
        second = _candide(folder / "a.txt")
        said = second.stderr.readline()
        assert "project is open in another Candide window" in said
        time.sleep(1)
        assert second.poll() is None and first.poll() is None  # a start window says it too
        assert [entry.pid for entry in entries()] == [first.pid]
    finally:
        for process in filter(None, (first, second)):
            process.kill()
            rest = process.communicate()[1]
            assert "Traceback" not in rest, rest


def test_the_folder_is_free_after_the_window(folder, monkeypatch):
    import prism

    from candide import __main__

    seen = []
    monkeypatch.setattr(prism, "run", lambda *_, **__: seen.append([entry.folder for entry in entries()]))
    __main__.main([str(folder)])
    assert seen == [[folder.resolve()]] and entries() == []
    claim(folder).release()


def test_a_taken_folder_shows_the_start_window_with_the_reason(folder, monkeypatch):
    import prism

    from candide import __main__

    shown = []
    monkeypatch.setattr(prism, "run", lambda window, **_: shown.append(window.message.value))
    held = claim(folder)
    __main__.main([str(folder)])
    assert shown == ["project is open in another Candide window"]
    held.release()


_FAKE_AGENT = pathlib.Path(__file__).parent / "agents" / "fake_agent.py"
_BACKGROUND = """
import pathlib, sys
from candide.core import herdr
from candide.core.agents import AgentSpec
import candide.agents.sessions, candide.ui.agents_window, prism
from candide import background
herdr.program = lambda: None
prism.has_syntax = False
spec = AgentSpec(name="fake", title="Fake", command=(sys.executable, {agent!r}))
candide.agents.sessions.load_agents = candide.ui.agents_window.load_agents = lambda: [spec]
{more}
sys.exit(background.run(pathlib.Path(sys.argv[1])))
"""


@pytest.fixture
def at_work(folder, tmp_path):
    """A project at work in the background, with a client of its door. `more` runs in it first."""
    Trust().trust(folder)
    started = []

    def start(more=""):
        script = tmp_path / "background.py"
        script.write_text(_BACKGROUND.format(agent=str(_FAKE_AGENT), more=textwrap.dedent(more)))
        process = subprocess.Popen(
            [sys.executable, str(script), str(folder)],
            env=os.environ | {"SDL_VIDEODRIVER": "offscreen"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        started.append(process)
        _until(lambda: process.poll() is not None or any(entry.background for entry in entries()))
        assert process.poll() is None, process.stderr.read()
        return process, Client(entries()[0])

    yield start
    for process in started:
        process.kill()
        process.communicate()


def _window(client, shown=True):
    _until(lambda: client.call("state")["window"] is shown)


def test_it_works_without_a_window_and_shows_one(folder, at_work):
    process, client = at_work("""
        import threading, time
        def close_when_asked():
            while True:
                time.sleep(0.05)
                if (pathlib.Path(sys.argv[1]) / "close").exists():
                    (pathlib.Path(sys.argv[1]) / "close").unlink(); prism.quit()
        threading.Thread(target=close_when_asked, daemon=True).start()
    """)
    client.call("start", agent="fake", seconds=60)
    client.call("send", text="hello")
    _until(lambda: not client.call("state")["agent"]["busy"])
    assert client.call("state")["window"] is False
    for _ in range(2):
        opening = _candide(folder / "a.txt")
        assert opening.wait(20) == 0, opening.stderr.read()
        _window(client)
        (folder / "close").touch()
        _window(client, False)
    told = []
    client.follow(lambda *about: told.append(about))
    assert [data["text"] for _id, name, data, _past in told if name == "Prompted"] == ["hello"]
    assert not client.call("state")["agent"]["ended"] and process.poll() is None
    client.call("quit")
    assert process.wait(20) == 0 and entries() == []


def test_an_untrusted_folder_is_refused(folder):
    process = _candide("--background", folder)
    said = process.communicate(timeout=30)[1]
    assert process.returncode == 2 and "not trusted" in said and entries() == []


def test_a_taken_folder_is_refused_in_the_background(folder):
    Trust().trust(folder)
    held = claim(folder)
    process = _candide("--background", folder)
    said = process.communicate(timeout=30)[1]
    assert process.returncode == 1 and "open in another Candide" in said
    held.release()


@pytest.mark.skipif(os.name == "nt", reason="Windows has no SIGTERM to handle")
@pytest.mark.parametrize("asked", [signal.SIGTERM, signal.SIGINT])
@pytest.mark.parametrize("windowed", [False, True])
def test_a_signal_ends_it_and_frees_the_folder(folder, at_work, asked, windowed):
    process, client = at_work()
    client.call("start", agent="fake", seconds=60)
    if windowed:
        client.call("show")
        _window(client)
    process.send_signal(asked)
    assert process.wait(20) == 0 and entries() == []
    assert "Traceback" not in process.stderr.read()
    with pytest.raises(DoorError):
        client.call("state")


def test_stopping_with_unsaved_edits_asks(folder, at_work):
    process, client = at_work("""
        import candide.ui.project_host as host
        real = host.build_window
        def edited(core):
            window = real(core)
            window._post(lambda: window._open("a.txt"))
            window._post(lambda: window._documents["a.txt"].set_text("two\\n"))
            return window
        host.build_window = edited
    """)
    client.call("show")
    _window(client)
    _until(lambda: client.call("unsaved") == ["a.txt"])
    assert client.call("quit") is False
    time.sleep(0.5)
    assert process.poll() is None and client.call("state")["window"]
    assert client.call("quit", ask=False) is True
    assert process.wait(20) == 0 and (folder / "a.txt").read_text() == "one\n"


def test_the_files_with_edits_are_read_on_the_windows_thread(folder, at_work):
    process, client = at_work("""
        import threading
        import candide.ui.project_host as host
        from candide.ui.unsaved import Unsaved
        real = host.build_window

        class Watched(Unsaved):
            def __iter__(self):
                assert threading.get_ident() == window._logic_thread, "read away from the window's thread"
                return super().__iter__()

        def watched(core):
            global window
            window = real(core)
            window._modified = Watched(window._unsaved_changed)
            window._post(lambda: window._open("a.txt"))
            window._post(lambda: window._documents["a.txt"].set_text("two\\n"))
            return window

        host.build_window = watched
    """)
    client.call("show")
    _window(client)
    _until(lambda: client.call("unsaved") == ["a.txt"])
    assert process.poll() is None


def test_a_folder_whose_project_is_stopping_is_opened_once_it_has(folder, at_work):
    _process, client = at_work("""
        import time
        from candide.core.core import Core
        real = Core.close
        Core.close = lambda self: (time.sleep(3), real(self))
    """)
    assert client.call("quit") is True
    with pytest.raises(DoorError, match="is stopping"):
        client.call("show")
    opening = _candide(folder)
    try:
        _until(lambda: [entry.pid for entry in entries()] == [opening.pid])
    finally:
        opening.kill()
        opening.communicate()


@pytest.mark.skipif(os.name == "nt", reason="Windows has no SIGHUP")
def test_it_outlives_its_terminal(folder, at_work):
    process, client = at_work()
    process.send_signal(signal.SIGHUP)
    time.sleep(0.5)
    assert process.poll() is None and client.call("state")["window"] is False


def test_the_manager_opens_once(folder):
    first = _candide("--manager")
    second = None
    try:
        _until(lambda: [entry.pid for entry in entries()] == [first.pid])
        second = _candide("--manager")
        assert "The manager is open already" in second.stderr.readline()
        time.sleep(1)
        assert second.poll() is None and first.poll() is None  # a start window says it too
    finally:
        for process in filter(None, (first, second)):
            process.kill()
            rest = process.communicate()[1]
            assert "Traceback" not in rest, rest


def test_the_managers_window_opens_and_closes_on_a_home_that_does_not_answer(monkeypatch):
    import prism

    from candide import __main__

    answers, shown = threading.Event(), []
    monkeypatch.setattr(__main__, "_PROMPT_SECONDS", 0.1)
    monkeypatch.setattr(__main__, "claim_kept", lambda: answers.wait(30))
    monkeypatch.setattr(prism, "run", lambda window, **_: shown.append(window.shown_text.text))
    begin = time.monotonic()
    try:
        __main__.main(["--manager"])
    finally:
        answers.set()
    assert time.monotonic() - begin < 10 and len(shown) == 1
    assert "Reading your projects" in shown[0]


@pytest.mark.parametrize("args", [["--manager", "--background"], ["--manager", "x"]])
def test_the_manager_takes_no_folder(args):
    process = _candide(*args)
    assert "--manager" in process.communicate(timeout=60)[1] and process.returncode == 2


def test_the_start_window_becomes_the_manager(monkeypatch):
    import prism

    from candide import __main__

    ran = []
    monkeypatch.setattr(prism, "run", lambda window, **_: setattr(window, "wants_manager", True))
    monkeypatch.setattr(os, "execv", lambda program, command: ran.append(command))
    __main__.main([])
    assert ran[0][-1] == "--manager"


def test_a_folder_whose_project_is_starting_is_opened_once_it_has(folder):
    held = claim(folder, background=True)
    shown = []
    door = Door({"show": lambda file=None: shown.append(file)}, None)
    threading.Timer(0.7, held.announce, [door.address, door.key]).start()
    try:
        assert _claim_or_show(folder, None) == (None, "")
        assert shown == [None]
    finally:
        door.close()
        held.release()


def test_a_project_that_never_finishes_starting_is_said_so(folder, monkeypatch):
    monkeypatch.setattr("candide.__main__._STARTING_SECONDS", 0.3)
    held = claim(folder, background=True)
    assert _claim_or_show(folder, None) == (None, "project is starting in the background, but does not finish")
    held.release()
