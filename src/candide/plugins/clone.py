"""Clones a repository into a new folder: a GitHub one with gh, which knows the user's sign-in, any
other address with git. `Clone.cancel` ends it from another thread; what it made so far is removed."""

from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import threading

from candide.core.new_project import clone_url
from candide.core.process_group import OWN_GROUP, own_group, signal_group
from candide.core.trust import Trust
from candide.plugins.github import _environment
from candide.plugins.github_model import remote_owner

_OWNER_NAME = re.compile(r"[A-Za-z0-9][\w.-]*/[\w.-]+")
_ADDRESS = re.compile(r"(https?|ssh|git)://.+|[\w.-]+@[\w.-]+:.+|(gh|gl):.+")
_FOLDER = re.compile(r"[\w.][\w.+-]*")
_STOP_SECONDS = 5.0


class CloneError(Exception):
    """A message for the user."""


def is_address(text: str) -> bool:
    """Whether `text` names a repository by itself: owner/name, or an address git can clone."""
    return bool(_OWNER_NAME.fullmatch(text) or _ADDRESS.fullmatch(text))


def folder_name(address: str) -> str:
    """The folder a clone of `address` makes, as git names it."""
    name = re.split(r"[/:]", address.rstrip("/"))[-1].removesuffix(".git")
    # A folder named .git (some systems ignore its case and a last dot) would become the repository
    # of the folder around it, with settings of the cloned one's choice.
    if not _FOLDER.fullmatch(name) or name.rstrip(".").lower() in ("", ".git"):
        raise CloneError(f"{address} does not name a repository")
    return name


def clone_command(address: str, folder: pathlib.Path) -> list[str]:
    url = f"https://github.com/{address.removesuffix('.git')}.git" if _OWNER_NAME.fullmatch(address) else clone_url(address)
    on_github = remote_owner(url)
    if on_github is not None and shutil.which("gh") is not None:
        return ["gh", "repo", "clone", "/".join(on_github), str(folder)]
    return ["git", "clone", "--", url, str(folder)]


class Clone:
    def __init__(self, address: str, parent: pathlib.Path):
        if not is_address(address):
            raise CloneError("Type owner/name or a repository's address")
        self.address = address
        self.folder = pathlib.Path(parent) / folder_name(address)
        self._lock = threading.Lock()
        self._process: subprocess.Popen | None = None
        self._cancelled = False

    def run(self) -> pathlib.Path:
        """Waits for the clone; CloneError says why there is none."""
        if self.folder.exists():
            raise CloneError(f"{self.folder} is already there")
        try:
            Trust().ask_about(self.folder)  # even inside a trusted folder: it comes from elsewhere
            self._start()
            _, err = self._process.communicate()
        except FileNotFoundError as error:
            raise CloneError("git is not installed") from error
        except ValueError as error:  # Trust.ask_about: without it the clone could pass for trusted
            raise CloneError(str(error)) from error
        if self._process.returncode == 0 and not self._cancelled:
            return self.folder
        shutil.rmtree(self.folder, ignore_errors=True)  # was not there before
        if self._cancelled:
            raise CloneError("Cancelled")
        lines = err.strip().splitlines()
        raise CloneError(lines[-1] if lines else f"could not clone {self.address}")

    def cancel(self) -> None:
        with self._lock:
            self._cancelled = True
            process = self._process
        if process is None or process.poll() is not None:
            return
        signal_group(process, kill=False)
        try:
            process.wait(_STOP_SECONDS)
        except subprocess.TimeoutExpired:
            signal_group(process, kill=True)

    def _start(self) -> None:
        with self._lock:
            if self._cancelled:
                raise CloneError("Cancelled")
            self._process = subprocess.Popen(
                clone_command(self.address, self.folder),
                cwd=self.folder.parent,
                env=_environment(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                **OWN_GROUP,
            )
            own_group(self._process)
