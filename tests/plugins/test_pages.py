"""Run File on an HTML page serves it here, and opens it in the browser."""

import threading
import time
import urllib.parse
import urllib.request

import pytest
from conftest import write_program
from plugins.test_fpga import new_core

from candide.core.commands import CALLER
from candide.core.trust import Trust
from candide.plugins import pages, run

SECONDS = 20.0


@pytest.fixture
def core(tmp_path, monkeypatch):
    root = tmp_path / "site"
    (root / "css").mkdir(parents=True)
    (root / "index.html").write_text("<html><body><p>hello</p></body></html>")
    (root / "other.html").write_text("<html><body>other</body></html>")
    (root / "css/site.css").write_text("body {}")
    (tmp_path / "bin").mkdir()
    monkeypatch.setenv("BROWSER", str(write_program(tmp_path / "bin", "no-browser", "")))
    Trust().trust(root)
    core = new_core(root)
    run.activate(core)
    pages.activate(core)
    yield core
    core.close()


def _start(core, as_agent, path):
    """Run File on `path`, as the window does in a worker: serving it waits for it to end."""
    said: list[str] = []

    def serve():
        said.append(as_agent(core, "run.file", path=path))

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return thread, said


def _address(core, path):
    """Where the Run panel says the page answers, once it says it."""
    give_up = time.monotonic() + SECONDS
    while time.monotonic() < give_up:
        last = core.output.last("run")
        found = next((line for line in (last[1] if last else []) if line.startswith(f"Serving {path} at ")), None)
        if found is not None:
            return found.removeprefix(f"Serving {path} at ")
        time.sleep(0.05)
    raise AssertionError(f"{path} was never served: {core.output.last('run')}")


_browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())


def _read(address):
    with _browser.open(address, timeout=SECONDS) as answer:
        return answer.status, answer.read()


def test_a_page_is_served_with_its_files_and_the_browser_is_told_where(core, as_agent):
    thread, said = _start(core, as_agent, "index.html")
    address = _address(core, "index.html")
    status, body = _read(address)
    assert status == 200
    assert b"<p>hello</p>" in body
    assert b"/.candide/changed?since=" in body
    assert _read(urllib.parse.urljoin(address, "/css/site.css")) == (200, b"body {}")
    core.commands.run("run.stop")
    thread.join(SECONDS)
    assert said == ["index.html is no longer served"]


def test_stop_ends_the_page_and_its_address_answers_no_more(core, as_agent):
    thread, said = _start(core, as_agent, "index.html")
    address = _address(core, "index.html")
    assert core.commands.run("run.stop") == "stopped"
    thread.join(SECONDS)
    assert not thread.is_alive()
    with pytest.raises(OSError):
        _read(address)


def test_the_window_offers_to_open_only_what_is_not_open_yet():
    ran = "/usr/bin/python -P -m candide.core.page_server /home/a/site index.html"
    assert pages.opens_the_browser(ran) and not pages.opens_the_browser(f"{ran} --no-browser")
    assert not pages.opens_the_browser("python -m http.server")


def test_a_second_page_takes_the_place_of_the_first(core, as_agent):
    first, first_said = _start(core, as_agent, "index.html")
    _address(core, "index.html")
    second, _ = _start(core, as_agent, "other.html")
    _address(core, "other.html")
    first.join(SECONDS)
    assert first_said == ["index.html is no longer served"]
    assert second.is_alive()
    core.commands.run("run.stop")
    second.join(SECONDS)


def test_a_page_runs_only_in_a_trusted_folder(core):
    Trust().distrust(core.workspace.root)
    assert "trust the folder first" in core.commands.run("run.file", path="index.html")
    assert core.output.last("run") is None


def test_a_page_of_another_folder_is_no_file_of_the_project(core, tmp_path):
    (tmp_path / "other.html").write_text("")
    assert core.commands.run("run.file", path="../other.html").endswith("is no file of the project")
    assert core.output.last("run") is None


def test_an_agent_s_page_opens_no_browser(core):
    root = core.workspace.root
    assert pages.argv_of(root, "index.html")[-1] != "--no-browser"
    before = CALLER.set(1)
    try:
        assert pages.argv_of(root, "index.html")[-1] == "--no-browser"
    finally:
        CALLER.reset(before)
