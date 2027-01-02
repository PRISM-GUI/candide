import json
import os
import subprocess
import sys
import time
import traceback
from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def _own_user_settings(tmp_path_factory, monkeypatch):
    """No test reads or writes the real user settings (the folders the user trusts), the real
    cache (the syntax definitions) or the real data folder (installed servers), on any system."""
    monkeypatch.setenv("CANDIDE_CONFIG_DIR", str(tmp_path_factory.mktemp("user-settings")))
    monkeypatch.setenv("CANDIDE_CACHE_DIR", str(tmp_path_factory.mktemp("cache")))
    monkeypatch.setenv("CANDIDE_DATA_DIR", str(tmp_path_factory.mktemp("data")))


@pytest.fixture(autouse=True)
def _nothing_raised_unseen(monkeypatch):
    """PRISM prints what a view or a callback raises and goes on: a page can be half empty in a test that passes."""
    raised = []

    def keep(kind, error, trace):
        raised.append("".join(traceback.format_exception(kind, error, trace)))
        sys.__excepthook__(kind, error, trace)

    monkeypatch.setattr(sys, "excepthook", keep)
    yield
    assert not raised, "a view or a callback raised:\n" + raised[0]


@pytest.fixture(autouse=True)
def _no_herdr(monkeypatch):
    """No test talks to the Herdr the user runs; test_herdr_real.py starts one of its own."""
    from candide.core import herdr

    monkeypatch.setattr(herdr, "program", lambda: None)


@pytest.fixture(autouse=True)
def _no_kde_syntax(request, monkeypatch):
    """Without the `syntax` marker the window sees a PRISM with no KDE definitions, so no test
    starts a download; a test with the marker keeps PRISM's own answer."""
    try:
        import prism
    except ImportError:
        return
    if request.node.get_closest_marker("syntax") is None:
        monkeypatch.setattr(prism, "has_syntax", False)


def process_alive(pid: int) -> bool:
    """Whether `pid` still runs; one that ended and was not waited for yet does not."""
    if os.name == "nt":  # os.kill(pid, 0) would send it a Ctrl+C
        listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True)
        return str(pid) in listed.stdout
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return bool(state.stdout.strip()) and not state.stdout.lstrip().startswith("Z")


@pytest.fixture
def as_agent():
    """Runs a command as the agent of session 1 does, once it is approved."""
    from candide.core.commands import CALLER

    def run(core, name, /, **arguments):
        before = CALLER.set(1)
        try:
            return core.commands.run(name, **arguments)
        finally:
            CALLER.reset(before)

    return run


PROGRAM = ".exe" if os.name == "nt" else ""  # what a compiler puts after a program's name


def remove(file, seconds=5.0):
    """Deletes a file of an open project. Windows refuses while anyone reads it, and Candide reads what just changed."""
    until = time.monotonic() + seconds
    while True:
        try:
            return file.unlink()
        except PermissionError:
            if time.monotonic() > until:
                raise
            time.sleep(0.02)


def write_program(folder, name, code):
    """A program named `name` in `folder` running `code` (Python), started by its name on every
    system; returns its path. Windows runs no script by itself: it gets a small .exe launcher."""
    if os.name != "nt":
        program = folder / name
        program.write_text(f"#!{sys.executable}\n{code}")
        program.chmod(0o755)
        return program
    from pip._vendor.distlib.scripts import ScriptMaker

    source = folder / "source"
    source.mkdir(exist_ok=True)
    (source / f"{name}.py").write_text(f"#!python\n{code}")
    maker = ScriptMaker(str(source), str(folder), add_launchers=True)
    maker.executable = sys.executable
    (made,) = maker.make(f"{name}.py")
    return type(folder)(made)


def write_fake_meson(tmp_path, monkeypatch):
    """A `meson` that logs its arguments, prints canned output, and for an update copies the
    wrap file from `after/`; the meson plugin runs it instead of the real one."""
    from candide.plugins import meson as meson_module

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    lines = [
        "import json, os, shutil, sys",
        "argv = sys.argv[1:]",
        'log_path = os.environ.get("FAKE_LOG")',
        "if log_path:",
        '    with open(log_path, "a", encoding="utf-8") as f:',
        "        f.write(json.dumps(argv) + chr(10))",
        'if len(argv) >= 3 and argv[0] in ("wrap", "subprojects") and argv[1] == "update":',
        "    name = argv[2]",
        '    after_dir = os.environ.get("FAKE_AFTER_DIR")',
        "    if after_dir:",
        "        src = os.path.join(after_dir, name + '.wrap')",
        "        if os.path.exists(src):",
        "            shutil.copyfile(src, os.path.join(os.getcwd(), 'subprojects', name + '.wrap'))",
        'out_path = os.environ.get("FAKE_OUTPUTS")',
        "outputs = {}",
        "if out_path and os.path.exists(out_path):",
        '    with open(out_path, encoding="utf-8") as f:',
        "        outputs = json.load(f)",
        'joined = " ".join(argv)',
        "for key, spec in outputs.items():",
        "    if key in joined:",
        "        if spec.get('sleep'):",
        "            import time",
        "            time.sleep(spec['sleep'])",
        "        print(spec.get('out', ''))",
        "        sys.exit(spec.get('code', 0))",
        "sys.exit(0)",
    ]
    meson = write_program(bin_dir, "meson", "\n".join(lines) + "\n")
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "meson_log.jsonl"))
    monkeypatch.setenv("FAKE_OUTPUTS", str(tmp_path / "meson_outputs.json"))
    monkeypatch.setenv("FAKE_AFTER_DIR", str(tmp_path / "after"))
    monkeypatch.setattr(meson_module, "meson_program", lambda: [str(meson)])
    return SimpleNamespace(
        log=tmp_path / "meson_log.jsonl",
        outputs=tmp_path / "meson_outputs.json",
        after=tmp_path / "after",
    )


def menu_items(window, menu):
    """What a menu of the bar shows, its submenus' items in their place."""

    def flat(items):
        return [each for item in items if item != "-" for each in (flat(item["items"]) if "items" in item else [item])]

    return flat(window._menu_bar._shown[menu])


_FAKE_VERSION_PROGRAM = r'''
import json, os, sys

arguments = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps([os.getcwd(), arguments]) + chr(10))
mode = os.environ.get("FAKE_MODE", "none")
if arguments[:1] == ["status"]:
    sys.stdout.buffer.write(b"M a.py" + bytes([0]) + b"! gone.py" + bytes([0]) + b"? new.py" + bytes([0]))
elif arguments[:1] == ["cat"]:
    sys.stdout.write("x = 1" + chr(10) + "y = 2" + chr(10))
elif arguments[:1] == ["commit"]:
    print("committed with mode " + mode)
elif arguments[:1] == ["log"]:
    print("abc123" + chr(9) + "Ana" + chr(9) + "2024-01-01 12:00 +0000" + chr(9) + "first change")
elif arguments[:1] == ["branch"]:
    print("default")
elif arguments[:1] == ["show"]:
    print("--- a/a.py")
    print("+++ b/a.py")
    print("+x = 1")
elif arguments[:1] in (["add"], ["discard"], ["update"], ["send"]):
    print("done")
else:
    print("not a command of the fake", file=sys.stderr)
    sys.exit(3)
'''

_FAKE_VERSION_FILE = r'''
title = "Fake"
folder = ".fake"
program = "fakevc"
install = "https://example.com/downloads"
environment = { FAKE_MODE = "1" }

[changes]
command = ["status"]
separator = "\u0000"
pattern = '^(?P<letter>[MA?!]) (?P<path>.+)$'
letters = { "!" = "D" }

[history]
command = ["log", "-l", "{count}"]
pattern = '^(?P<commit>\S+)\t(?P<author>[^\t]*)\t(?P<date>[^\t]*)\t(?P<subject>.*)$'

[commands]
text = ["cat", "{path}"]
commit = ["commit", "-m", "{message}", "--", "{paths}"]
add = ["add", "{path}"]
discard = ["discard", "{path}"]
show = ["show", "{commit}"]
branch = ["branch"]
update = ["update"]
send = ["send"]
'''


def _without_history() -> str:
    """The same file without its `[history]` section, as subversion's: its log is not one line per commit."""
    start = _FAKE_VERSION_FILE.index("[history]")
    return _FAKE_VERSION_FILE[:start] + _FAKE_VERSION_FILE[_FAKE_VERSION_FILE.index("[commands]") :]


def write_fake_version_control(tmp_path, monkeypatch, trusted=True, installed=True, history=True):
    """A folder `work` whose version control is a fake program, named by a file of the user's own; the program logs each
    call in `tmp_path/log.jsonl`. Returns its folder and that log. `installed`: the program is on the PATH; `history`: the
    file lists its commits."""
    from candide.core.extensions import own_folder
    from candide.core.trust import Trust

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if installed:
        write_program(bin_dir, "fakevc", _FAKE_VERSION_PROGRAM)
    folder = own_folder("versions")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "fake.toml").write_text(_FAKE_VERSION_FILE if history else _without_history(), encoding="utf-8")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "log.jsonl"))
    root = tmp_path / "work"
    root.mkdir()
    (root / ".fake").mkdir()
    (root / "a.py").write_text("x = 1\ny = 3\n")
    (root / "new.py").write_text("w = 0\n")
    if trusted:
        Trust().trust(root)
    return SimpleNamespace(root=root, log=tmp_path / "log.jsonl")


def fake_calls(log):
    """What the fake version control's program was told, each call: its folder and its arguments."""
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []



def pytest_addoption(parser):
    parser.addoption("--times", type=int, default=1, help="run each test that many times: for one that fails now and then")


def pytest_generate_tests(metafunc):
    if (times := metafunc.config.getoption("--times")) > 1:
        metafunc.fixturenames.append("_time")
        metafunc.parametrize("_time", range(times), ids=lambda number: f"time{number}")
