"""Bring a project made from a Copier template up to the template's newest release."""

from __future__ import annotations

import dataclasses
import re
import subprocess
from pathlib import Path

import yaml
from plumbum import local

from candide.core.files import read_regular
from candide.core.new_project import (
    ANSWERS, _COPY_LOCK, _GIT_ENV, _GIT_SAFE, _PRISM_SOURCE, NeedsTrust, NewProjectError, newest_release,
)

_MAX_BYTES = 1_000_000
_PINS = {"pyproject.toml": '"prism-gui>={}"', "subprojects/prism.wrap": "revision = v{}\n"}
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
        said = yaml.safe_load(read_regular(answers, _MAX_BYTES, allow_symlink=False).decode("utf-8"))
    except (OSError, ValueError, yaml.YAMLError, RecursionError):
        return None
    if not isinstance(said, dict) or not isinstance(said.get("_src_path"), str):
        return None
    return Made(said["_src_path"], str(said.get("_commit") or ""))


def needs_trust(made: Made, trusts) -> bool:
    """Even a template without commands: it writes in a repository, where a `.git/config` of its own would run programs."""
    return made.source != _PRISM_SOURCE and not trusts(made.source)


def _run_update(*args, **keywords) -> None:
    import copier  # here: slow to import, and few windows need it

    copier.run_update(*args, **keywords)


def update(root: Path, trusts, *, run=_run_update, newest=newest_release) -> Updated:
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
    pins = _pinned(newest(made.source), made.release) if _pins_prism(root, made) else {}
    try:
        with _COPY_LOCK, local.env(**_GIT_ENV):
            run(str(root), defaults=True, overwrite=True, skip_answered=True, unsafe=True, quiet=True, **pins)
    except Exception as error:
        raise NewProjectError(_said(str(error))) from error
    now = made_from(root) or made
    conflicts = _names(root, "diff", "--name-only", "--diff-filter=U")
    changed = {*_names(root, "diff", "--name-only", "HEAD"), *_names(root, "ls-files", "--others", "--exclude-standard")}
    return Updated(made.source, made.release, now.release, tuple(sorted(changed)), tuple(sorted(set(conflicts))))


def _pins_prism(root: Path, made: Made) -> bool:
    """New Project pins the PRISM of an app to a release, where the template by itself takes a commit's name."""
    release = made.release.removeprefix("v")
    return made.source == _PRISM_SOURCE and any(pin.format(release) in _text(root / name) for name, pin in _PINS.items())


def _pinned(release: str | None, before: str) -> dict:
    """What makes Copier write `before` in the project as it was, so that it matches what New Project made, and
    `release` in the new one. The template never writes it in the answers: it is not asked."""
    if release is None:
        return {}
    # simplify: Copier's merge of a file changed on the same lines by the user keeps `before` in it; the way out is a
    # template that names the release itself.
    return {"vcs_ref": release, "data": {"prism_ref": release}, "user_defaults": {"prism_ref": before}}


def _text(path: Path) -> str:
    try:
        return read_regular(path, _MAX_BYTES, allow_symlink=False).decode("utf-8", errors="replace").replace("\r\n", "\n")
    except (OSError, ValueError):
        return ""


def _said(problem: str) -> str:
    if "is dirty" in problem:
        return "Commit or put aside your changes first: the update is then easy to look at, and to undo"
    return problem


def _names(root: Path, *asked: str) -> list[str]:
    done = subprocess.run(["git", *_GIT_SAFE, "-C", str(root), *asked, "-z"], capture_output=True, text=True)
    if done.returncode:
        raise NewProjectError(f"The project was updated, but git could not say what changed: {done.stderr.strip()[:300]}")
    return [name for name in done.stdout.split("\0") if name]
