import os
import subprocess
import sys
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
