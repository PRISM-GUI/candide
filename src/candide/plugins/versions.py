"""A version control that is not git, the one a small file describes: it runs the program's commands in the project's
folder, as Git does, and never in a folder the user does not trust."""

from __future__ import annotations

import dataclasses
import difflib
import os
import pathlib
import subprocess

from candide.core.declared_versions import (
    Commit,
    DeclaredVersion,
    changes_in,
    declared_and_unusable,
    filled,
    history_in,
    version_control_of,
)
from candide.core import programs
from candide.core.files import as_document, is_own_file, read_regular
from candide.core.notebook import MOST_BYTES
from candide.core.trust import Trust
from candide.core.workspace import names_a_project_file

_SECONDS = 10.0
_NETWORK_SECONDS = 60.0
_HOOK_SECONDS = 300.0  # what may run the user's own hooks: a check of the whole project takes minutes
_COUNT = 50  # commits of the history


def _said(err: bytes, code: int) -> str:
    said = err.decode("utf-8", "replace").strip()
    return said or f"it ended with code {code}"


class Versions:
    """One working copy, driven through the program its file names."""

    def __init__(self, root: pathlib.Path, declared: DeclaredVersion):
        self.root = pathlib.Path(root)
        self.declared = declared

    @property
    def title(self) -> str:
        return self.declared.title

    def available(self) -> bool:
        """The program is installed."""
        return self._program() is not None

    def _program(self) -> str | None:
        return programs.find(self.declared.program, outside=[self.root])

    def changes(self) -> list[tuple[str, str]]:
        """The files that differ from the last commit, each with Candide's letter."""
        code, out, err = self._run(filled(self.declared.changes.command))
        if code != 0:
            raise RuntimeError(_said(err, code))
        return changes_in(self.declared.changes, out.decode("utf-8", "replace"))

    def text(self, path: str) -> str | None:
        """The file as it was committed, its lines ended as in a document; None when it is not there."""
        if not names_a_project_file(path):
            return None
        code, out, _err = self._run(filled(self.declared.commands.text, path=path))
        return as_document(out.decode("utf-8", "replace")) if code == 0 else None

    def diff(self, path: str) -> str:
        """What changed in the file since the last commit, made from what was committed and what the disk has: no command
        of the program does that for every control."""
        before = (self.text(path) or "").splitlines(keepends=True)
        after = self.disk_text(path).splitlines(keepends=True)
        return "".join(difflib.unified_diff(before, after, f"a/{path}", f"b/{path}"))

    def disk_text(self, path: str) -> str:
        """The file as it is on the disk, its lines ended as in a document; "" when it is not there or is no text."""
        if not names_a_project_file(path) or not is_own_file(self.root.resolve(), path):
            return ""
        try:
            return as_document(read_regular(self.root / path, MOST_BYTES, allow_symlink=False).decode())
        except (OSError, ValueError):
            return ""

    def commit(self, message: str, paths: list[str]) -> tuple[bool, str]:
        """Commit those files, with that message."""
        if outside := next((path for path in paths if not names_a_project_file(path)), None):
            return False, f"{outside} is not a file of the project"
        return self._command("commit", _HOOK_SECONDS, message=message, paths=paths)

    def add(self, path: str) -> tuple[bool, str]:
        """Have the version control follow a file it does not follow yet."""
        return self._command("add", path=path)

    def discard(self, path: str) -> tuple[bool, str]:
        """Put the file back as it was committed."""
        return self._command("discard", path=path)

    def show(self, commit: str) -> tuple[bool, str]:
        """What that commit changed."""
        return self._command("show", commit=commit)

    def branch(self) -> str:
        """The branch of the working copy; "" when the file names no command for it."""
        ok, said = self._command("branch")
        return said.strip() if ok else ""

    def update(self) -> tuple[bool, str]:
        """Take what the others sent."""
        return self._command("update", _NETWORK_SECONDS)

    def send(self) -> tuple[bool, str]:
        """Send what is committed here."""
        return self._command("send", _NETWORK_SECONDS)

    def history(self, count: int = _COUNT) -> list[Commit]:
        """The last `count` commits, as the program lists them; none when the file names no command for them."""
        said = self.declared.history
        if said is None:
            return []
        code, out, _err = self._run(filled(said.command, count=count))
        return history_in(said, out.decode("utf-8", "replace")) if code == 0 else []

    def _command(self, name: str, timeout: float = _SECONDS, **values: object) -> tuple[bool, str]:
        """Runs the command the file names `name`, with what is known put in it."""
        words = getattr(self.declared.commands, name)
        if words is None:
            return False, f"{self.title} has no {name} command in its file"
        return self._action(filled(words, **values), timeout)

    def _action(self, argv: list[str], timeout: float = _SECONDS) -> tuple[bool, str]:
        code, out, err = self._run(argv, timeout)
        return code == 0, (out + err).decode("utf-8", "replace")

    def _run(self, argv: list[str], timeout: float = _SECONDS) -> tuple[int, bytes, bytes]:
        """What the program wrote, as it wrote it, within `timeout` seconds; it is given nothing to read."""
        if not Trust().trusts(self.root):
            raise RuntimeError("Trust this folder first")
        if (program := self._program()) is None:
            raise RuntimeError(f"{self.declared.program} is not installed")
        try:
            result = subprocess.run(
                [program, *argv],
                check=False,
                cwd=self.root,
                env={**os.environ, **self.declared.environment},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return -1, b"", b"timed out"
        except OSError as error:
            raise RuntimeError(f"{self.declared.program}: {error.strerror}") from error
        return result.returncode, result.stdout, result.stderr


class VersionsPlugin:
    """The version control's commands, registered for the palette, the console and the agents."""

    def __init__(self, core, versions: Versions):
        self._core = core
        self._versions = versions
        for name, function, mutating in (
            ("versions.status", self.status, False),
            ("versions.diff", self.diff, False),
            ("versions.history", self.history, False),
            ("versions.commit", self.commit, True),
        ):
            core.commands.command(name, mutating=mutating)(function)

    def stop(self) -> None:
        self._core.versions = None

    def status(self) -> list[dict]:
        """The files that differ from the last commit, each with its path and its letter."""
        return [{"path": path, "letter": letter} for path, letter in self._versions.changes()]

    def diff(self, path: str) -> str:
        """What changed in the file since the last commit."""
        return self._versions.diff(path)

    def history(self, count: int = _COUNT) -> list[dict]:
        """The last commits: sha, author, date and subject of each."""
        return [dataclasses.asdict(commit) for commit in self._versions.history(count)]

    def commit(self, message: str, paths: list[str]) -> tuple[bool, str]:
        """Commit those files with that message."""
        return self._versions.commit(message, paths)


def activate(core):
    root = core.workspace.root
    declared, unusable = declared_and_unusable()
    core.plugin_failures.extend(unusable)  # a file of the user that cannot be used says so, whatever is found here
    found = version_control_of(core.workspace.files(), root, declared)
    if found is None:
        return None
    versions = Versions(root, found)
    core.versions = versions
    if not Trust().trusts(root) or not versions.available():
        return None
    return VersionsPlugin(core, versions).stop
