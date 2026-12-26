"""The submodules of a project: other repositories it keeps in folders of its own, each at one commit. A clone leaves these
folders empty, and a pull leaves them at the commit of before; the build then fails for a reason nobody sees."""

from __future__ import annotations

import pathlib
from collections.abc import Sequence
from typing import NamedTuple

from candide.plugins.git import Git
from candide.plugins.git_answers import plain

_MOST_SECONDS = 3600.0  # some are gigabytes
_LINK = "160000"  # the mode of a submodule in git's index
_SAYS = r"^submodule\..*\.(path|update|active)$"


class Submodules(NamedTuple):
    """Folders, from the top of the repository."""

    missing: tuple[str, ...] = ()
    behind: tuple[str, ...] = ()  # at a commit the project asked for before; never one where the user works


class GitSubmodules:
    def __init__(self, git: Git):
        self._git = git
        self._top: pathlib.Path | None = None
        self._asked_before: dict[tuple[str, str], bool] = {}

    def now(self) -> Submodules:
        top = self._folder()
        if not (top / ".gitmodules").is_file():
            return Submodules()
        paths = self._listed(self._wanted(top))
        missing = tuple(path for path in paths if not (top / path / ".git").exists())
        return Submodules(missing, tuple(path for path in self._moved(set(paths) - set(missing)) if self._is_behind(path)))

    def update(self, paths: Sequence[str]) -> tuple[bool, str]:
        """Fetches the missing ones, and puts the others at the commit the project asks for. Files changed there stay."""
        ok, output = self._git._action(
            ["git", "submodule", "update", "--init", "--recursive", "--jobs=4", "--", *map(_literal, paths)], _MOST_SECONDS
        )
        if not ok:
            return False, _why(output)
        return True, f"The submodule {paths[0]} is as the project asks" if len(paths) == 1 else f"{len(paths)} submodules are as the project asks"

    def _folder(self) -> pathlib.Path:
        if self._top is None:
            self._top = pathlib.Path(self._git._run(["git", "rev-parse", "--show-toplevel"])[1].strip() or self._git.root)
        return self._top

    def _wanted(self, top: pathlib.Path) -> list[str]:
        """The folders .gitmodules names, but for those it or the user's settings leave out."""
        said: dict[str, dict[str, str]] = {}
        for file in (["--file", str(top / ".gitmodules")], []):
            for entry in self._git._run(["git", "config", "-z", *file, "--get-regexp", _SAYS])[1].split("\0"):
                key, _, value = entry.partition("\n")
                name, _, field = key.rpartition(".")
                said.setdefault(name, {})[field] = value
        return [each["path"] for each in said.values() if each.get("path") and each.get("update") != "none" and each.get("active") != "false"]

    def _listed(self, paths: list[str]) -> list[str]:
        """Those git has as submodules: .gitmodules may name others."""
        if not paths:
            return []
        out = self._git._run(["git", "ls-files", "-z", "--stage", "--full-name", "--", *map(_literal, paths)])[1]
        entries = (entry.partition("\t") for entry in out.split("\0"))
        return sorted({path for how, _, path in entries if how.startswith(_LINK)})

    def _moved(self, paths: set[str]) -> list[str]:
        """Those at another commit than the project asks for."""
        if not paths:
            return []
        out = self._git._run(["git", "diff-files", "--raw", "-z", "--no-relative", "--ignore-submodules=dirty", "--", *map(_literal, paths)])[1]
        return out.split("\0")[1::2]

    def _is_behind(self, path: str) -> bool:
        """At a commit that the project asked for once, and on no branch: `git submodule update` left it there."""
        inside = ["git", "-C", str(self._folder() / path)]
        on_a_branch = self._git._run([*inside, "symbolic-ref", "-q", "HEAD"])[0] == 0
        commit = self._git._run([*inside, "rev-parse", "--verify", "-q", "HEAD"])[1].strip()
        if on_a_branch or not commit:
            return False
        if (path, commit) not in self._asked_before:
            log = ["git", "log", "--all", "-1", "--no-show-signature", "--format=%H", f"--find-object={commit}", "--", _literal(path)]
            self._asked_before[path, commit] = bool(self._git._run(log)[1].strip())
        return self._asked_before[path, commit]


def _why(output: str) -> str:
    """The first thing that went wrong: what git says after it is that it gave up."""
    if (said := plain(output)) != output:
        return said
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return next((line for line in lines if line.startswith(("fatal:", "error:", "ERROR:"))), lines[-1] if lines else "git failed")


def _literal(path: str) -> str:
    return f":(top,literal){path}"
