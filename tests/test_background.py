"""Candide's processes on one folder: real ones, on SDL's offscreen driver."""

import os
import subprocess
import sys
import time

import pytest

from candide.core.registry import claim, entries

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
