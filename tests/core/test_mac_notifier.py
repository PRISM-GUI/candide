"""The app that sends notifications on a Mac; on other systems a stand-in for the programs that make it."""

import pathlib
import plistlib
import subprocess
import sys
import threading

import pytest

from candide.core import desktop, mac_notifier
from candide.core.desktop import Desktop


@pytest.fixture
def stand_ins(tmp_path, monkeypatch):
    """`osacompile` and `codesign` that leave an app whose program keeps what it was told."""
    ran = []

    def run(*argv):
        ran.append(argv)
        if argv[0].endswith("osacompile"):
            contents = pathlib.Path(argv[2]) / "Contents"
            (contents / "MacOS").mkdir(parents=True)
            (contents / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "applet", "CFBundleName": "x"}))
            program = contents / "MacOS" / "applet"
            program.write_text('#!/bin/sh\ncd "$(dirname "$0")/../../.."\ncat "$CANDIDE_NOTE.title" "$CANDIDE_NOTE.text" > shown\n')
            program.chmod(0o755)

    monkeypatch.setattr(mac_notifier, "_run", run)
    monkeypatch.setattr(mac_notifier.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    monkeypatch.setattr(desktop, "user_state", lambda: tmp_path)
    monkeypatch.setattr(desktop, "_LOOK_SECONDS", 0.01)
    return ran


def _folder(state):
    (folder,) = state.glob("notifier-*")
    return folder


def _wait(until):
    for _ in range(500):
        if until():
            return
        threading.Event().wait(0.01)
    pytest.fail("never")


def test_the_app_is_made_once_with_a_name_of_its_own(tmp_path, stand_ins):
    app = mac_notifier.made(tmp_path)
    assert mac_notifier.made(tmp_path) == app and len(stand_ins) == 2
    about = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    assert about["CFBundleIdentifier"] == "org.prism-gui.candide.notifier" and about["CFBundleExecutable"] == "applet"
    assert stand_ins[1][0] == "codesign"  # after the change


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands in")
def test_a_click_is_told_to_the_candide_that_sent_it(tmp_path, stand_ins):
    clicked, here = threading.Event(), Desktop()
    assert here.notify("CI failed \u2013 demo", "tests é", clicked.set)
    _wait(lambda: list(tmp_path.glob("notifier-*/shown")))
    folder = _folder(tmp_path)
    _wait(lambda: (folder / "shown").read_text(encoding="utf-8") == "CI failed \u2013 demotests é")
    assert not clicked.is_set()
    (folder / f"{(folder / 'last').read_text()}.clicked").touch()  # as the app does
    assert clicked.wait(5)
    _wait(lambda: not list(folder.glob("*.t*")) and not list(folder.glob("*.clicked")))


def test_without_the_app_the_notification_still_shows(tmp_path, stand_ins, monkeypatch):
    def fail(*argv):
        raise subprocess.CalledProcessError(1, argv)

    monkeypatch.setattr(mac_notifier, "_run", fail)
    shown = []
    here = Desktop()
    monkeypatch.setattr(here, "_show", lambda argv, _clicked: shown.append(argv[0]))
    here.notify("a", "b", lambda: None)
    _wait(lambda: shown == ["osascript"])
    assert not list(tmp_path.glob("notifier-*"))


@pytest.mark.skipif(sys.platform != "darwin", reason="needs a Mac")
def test_macos_makes_the_real_app(tmp_path):
    app = mac_notifier.made(tmp_path)
    assert app is not None
    subprocess.run(["codesign", "--verify", str(app)], check=True)
    assert pathlib.Path(mac_notifier._program(app)).is_file()
