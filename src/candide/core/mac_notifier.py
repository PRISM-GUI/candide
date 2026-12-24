"""macOS shows a notification as from the app that sent it, and a click opens that app: with `osascript` that is
Script Editor. So a small app of Candide's own sends them, made on this computer by macOS' own `osacompile`. A click
runs it again, without a note to show: it brings forward the Candide that sent the last one, and leaves it a file."""

from __future__ import annotations

import hashlib
import os
import pathlib
import plistlib
import shutil
import subprocess
import tempfile
import threading

_SCRIPT = """\
use framework "AppKit"
use scripting additions

on notesFolder()
	return (do shell script "/usr/bin/dirname " & quoted form of (POSIX path of (path to me))) & "/"
end notesFolder

on textIn(fileName)
	return do shell script "/bin/cat " & quoted form of (notesFolder() & fileName)
end textIn

on run
	set noteName to system attribute "CANDIDE_NOTE"
	if noteName is "" then
		noteClicked()
	else
		display notification (textIn(noteName & ".text")) with title (textIn(noteName & ".title"))
		delay 1
	end if
end run

on reopen
	noteClicked()
end reopen

on noteClicked()
	set noteName to textIn("last")
	do shell script "/usr/bin/touch " & quoted form of (notesFolder() & noteName & ".clicked")
	set senderId to (do shell script "/bin/echo " & quoted form of noteName & " | /usr/bin/cut -d- -f1") as integer
	set senderApp to current application's NSRunningApplication's runningApplicationWithProcessIdentifier:senderId
	if senderApp is not missing value then senderApp's activateWithOptions:3
end noteClicked
"""
_BUILD_SECONDS = 60
_ABOUT = {
    "CFBundleIdentifier": "org.prism-gui.candide.notifier",
    "CFBundleName": "Candide",
    "CFBundleDisplayName": "Candide",
    "LSUIElement": True,  # not in the Dock
}
_making = threading.Lock()


def made(state: pathlib.Path) -> pathlib.Path | None:
    """The app, made the first time and when this file changed; None when this computer cannot."""
    # A folder a version: an app that changed under macOS' feet keeps its old look and rights.
    version = hashlib.sha256(repr((_SCRIPT, _ABOUT)).encode()).hexdigest()[:12]
    folder = state / f"notifier-{version}"
    app = folder / "Candide.app"
    with _making:
        return app if app.is_dir() or _make(folder) else None


def _make(folder: pathlib.Path) -> bool:
    compiler = shutil.which("osacompile")
    if compiler is None:
        return False
    try:
        folder.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="notifier-", dir=folder.parent) as parent:
            new = pathlib.Path(parent) / "new"
            new.mkdir()
            app = new / "Candide.app"
            _run(compiler, "-o", str(app), "-e", _SCRIPT)
            about = app / "Contents" / "Info.plist"
            about.write_bytes(plistlib.dumps({**plistlib.loads(about.read_bytes()), **_ABOUT}))
            _run("codesign", "--force", "--sign", "-", str(app))  # the signature told of the old Info.plist
            new.rename(folder)
    except (OSError, ValueError, subprocess.SubprocessError):
        return (folder / "Candide.app").is_dir()  # another Candide made it meanwhile
    return True


def _run(*argv: str) -> None:
    subprocess.run(argv, check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=_BUILD_SECONDS)


class Note:
    """One notification: what the app is told, and whether it was clicked."""

    _count = 0

    def __init__(self, app: pathlib.Path, title: str, text: str):
        with _making:
            Note._count += 1
            self._name = f"{os.getpid()}-{Note._count}"
        self._app, self._folder = app, app.parent
        self._file("title").write_text(title, encoding="utf-8")
        self._file("text").write_text(text, encoding="utf-8")
        self._file("clicked").unlink(missing_ok=True)

    def _file(self, kind: str) -> pathlib.Path:
        return self._folder / f"{self._name}.{kind}"

    def show(self) -> None:
        # simplify: a click on an older notification still on the screen counts for the last one: macOS does not say which.
        (self._folder / "last").write_text(self._name, encoding="utf-8")
        environment = {**os.environ, "CANDIDE_NOTE": self._name}
        subprocess.run(
            [_program(self._app)], env=environment, check=True, timeout=_BUILD_SECONDS,
            stdin=subprocess.DEVNULL, capture_output=True,
        )

    def clicked(self) -> bool:
        return self._file("clicked").exists()

    def close(self) -> None:
        for kind in ("title", "text", "clicked"):
            self._file(kind).unlink(missing_ok=True)


def _program(app: pathlib.Path) -> str:
    name = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())["CFBundleExecutable"]
    return str(app / "Contents" / "MacOS" / name)
