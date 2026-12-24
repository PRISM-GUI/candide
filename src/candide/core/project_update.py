"""Bring a project made from a Copier template up to the template's newest release."""

from __future__ import annotations

import dataclasses
import re
import subprocess
from pathlib import Path

import copier
import yaml
from plumbum import local

from candide.core.new_project import ANSWERS, _COPY_LOCK, _GIT_ENV, _GIT_SAFE, _PRISM_SOURCE, NeedsTrust, NewProjectError

_MAX_BYTES = 1_000_000
# A tag's name, never a commit's: GitHub serves the commits of a project's forks as if they were its own, and the
# commands of the release named here run too.
_RELEASE = re.compile(r"(v\d+|v?\d+(\.\d+)+)((a|b|rc|\.post)\d+)?")


@dataclasses.dataclass(frozen=True)
class Made:
    """What the project says it was made from."""

    source: str
    release: str


@dataclasses.dataclass(frozen=True)
class Updated:
    source: str
    before: str
    after: str
    changed: tuple[str, ...]
    conflicts: tuple[str, ...]  # their files hold both sides, between <<<<<<< and >>>>>>>


def made_from(root: Path) -> Made | None:
    answers = root / ANSWERS
    try:
        if answers.is_symlink() or answers.stat().st_size > _MAX_BYTES:
            return None
        said = yaml.safe_load(answers.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError, RecursionError):
        return None
    if not isinstance(said, dict) or not isinstance(said.get("_src_path"), str):
        return None
    return Made(said["_src_path"], str(said.get("_commit") or ""))


def needs_trust(made: Made, trusts) -> bool:
    """Even a template without commands: it writes in a repository, where a `.git/config` of its own would run programs."""
    return made.source != _PRISM_SOURCE and not trusts(made.source)


def update(root: Path, trusts, *, run=copier.run_update) -> Updated:
    """`trusts(source)`: whether the user trusts this template. The project must be one the user trusts."""
    made = made_from(root)
    if made is None:
        raise NewProjectError("This project was not made from a template")
    if made.source.startswith("-"):  # git would read it as an option
        raise NewProjectError(f"Not a template: {made.source}")
    if needs_trust(made, trusts):
        raise NeedsTrust(made.source)
    if not _RELEASE.fullmatch(made.release):
        raise NewProjectError(f"The project does not say which release of {made.source} it was made from")
    try:
        with _COPY_LOCK, local.env(**_GIT_ENV):
            run(str(root), defaults=True, overwrite=True, skip_answered=True, unsafe=True, quiet=True)
    except Exception as error:
        raise NewProjectError(_said(str(error))) from error
    now = made_from(root) or made
    conflicts = _names(root, "diff", "--name-only", "--diff-filter=U")
    changed = {*_names(root, "diff", "--name-only", "HEAD"), *_names(root, "ls-files", "--others", "--exclude-standard")}
    return Updated(made.source, made.release, now.release, tuple(sorted(changed)), tuple(sorted(set(conflicts))))


def _said(problem: str) -> str:
    if "is dirty" in problem:
        return "Commit or put aside your changes first: the update is then easy to look at, and to undo"
    return problem


def _names(root: Path, *asked: str) -> list[str]:
    done = subprocess.run(["git", *_GIT_SAFE, "-C", str(root), *asked, "-z"], capture_output=True, text=True)
    return [name for name in done.stdout.split("\0") if name]
