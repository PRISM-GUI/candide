"""The client with a program that speaks as Neovim does, over pipes."""

import sys
import threading
import time

import pytest

from candide.neovim.client import NeovimClient, NeovimError

pytestmark = pytest.mark.timeout(30)

_PEER = """
import os, signal, subprocess, sys, time
from candide.neovim import msgpack
read = lambda: msgpack.read(sys.stdin.buffer)
def say(*message):
    sys.stdout.buffer.write(msgpack.pack(list(message)))
    sys.stdout.buffer.flush()
"""


@pytest.fixture
def start(tmp_path):
    clients = []

    def run(code):
        program = tmp_path / "peer.py"
        program.write_text(_PEER + code)
        told, ended = [], threading.Event()
        clients.append(NeovimClient([sys.executable, str(program)], tmp_path, lambda *each: told.append(each), ended.set))
        return clients[-1], told, ended

    yield run
    for client in clients:
        client.close()


def test_calls_are_answered_or_refused_in_any_order(start):
    client, told, _ended = start("""
_, first, name, arguments = read()
_, second, *_ = read()
say(2, "event", [name, arguments])
say(1, second, [0, "no such thing"], None)
say(1, first, None, {"sum": 3})
read()
""")
    added, refused = client.request("add", 1, [2]), client.request("nothing")
    assert added.result(10) == {"sum": 3}
    with pytest.raises(NeovimError, match="no such thing"):
        refused.result(10)
    assert told == [("event", ["add", [1, [2]]])]


def test_a_question_is_refused_so_that_neovim_goes_on(start):
    client, _told, _ended = start("""
say(0, 7, "clipboard", [])
question, answer = sorted([read(), read()], key=lambda each: each[0])
say(1, question[1], None, answer)
read()
""")
    assert client.request("what").result(10) == [1, 7, "Candide has no clipboard", None]


def test_its_end_is_said_and_fails_what_waits(start):
    client, _told, ended = start("read(); print('oh no', file=sys.stderr)")
    with pytest.raises(NeovimError, match="ended"):
        client.request("anything").result(10)
    assert ended.wait(10) and client.stderr_tail() == ["oh no"]
    with pytest.raises(NeovimError, match="ended"):
        client.request("later").result(10)
    client.notify("later")


def test_nonsense_ends_it(start):
    client, _told, ended = start("sys.stdout.buffer.write(bytes([0xc1])); sys.stdout.flush(); time.sleep(60)")
    assert ended.wait(10)
    assert client.process.wait(10) != 0


def test_a_peer_that_does_not_read_does_not_hold_the_caller(start):
    client, _told, _ended = start("time.sleep(60)")
    before = time.monotonic()
    for _ in range(10):
        client.notify("paste", "x" * 1_000_000)
    assert time.monotonic() - before < 2


@pytest.mark.skipif(sys.platform == "win32", reason="signals")
def test_one_that_does_not_want_to_end_is_ended_with_what_it_started(start):
    from conftest import process_alive

    client, told, _ended = start("""
signal.signal(signal.SIGTERM, signal.SIG_IGN)
child = subprocess.Popen([sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"])
time.sleep(0.5)
say(2, "child", [child.pid])
time.sleep(60)
""")
    end = time.monotonic() + 10
    while not told and time.monotonic() < end:
        time.sleep(0.02)
    client.close(grace=0.2)
    child = told[0][1][0]
    while process_alive(child) and time.monotonic() < end:
        time.sleep(0.02)
    assert not process_alive(child) and client.process.poll() is not None
