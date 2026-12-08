"""Generate a project from a template with Copier, then make its first commit."""

from __future__ import annotations

import dataclasses
import functools
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import copier
import copier.errors
from plumbum import local

from candide.core.copier_form import Question, load_questions
from candide.core.templates import Template

_PRISM_SOURCE = "gh:PRISM-GUI/PRISM"
_GIT_SAFE = ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false"]
_GIT_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_COUNT": "2",
    "GIT_CONFIG_KEY_0": "core.fsmonitor",
    "GIT_CONFIG_VALUE_0": "false",
    "GIT_CONFIG_KEY_1": "core.hooksPath",
    "GIT_CONFIG_VALUE_1": "/dev/null",
}  # env config beats the config of the template's own repository, which could name programs to run
_IDENTITY = ["-c", "user.name=Candide", "-c", "user.email=candide@localhost"]


class NeedsTrust(Exception):
    """Copier refused the template: it runs commands."""


class NewProjectError(Exception):
    """The message is shown to the user."""


@dataclasses.dataclass(frozen=True)
class Generated:
    folder: Path
    note: str = ""


def destination(text: str) -> Path:
    if not text.strip():
        raise NewProjectError("Choose a destination folder")
    try:
        return (Path.home() / Path(text.strip()).expanduser()).resolve()
    except (RuntimeError, ValueError) as error:
        raise NewProjectError(f"Not a usable folder: {text.strip()}") from error


def rewrite_answers(dest: Path, version: str) -> None:
    path = dest / ".copier-answers.yml"
    replacements = {"_src_path": _PRISM_SOURCE, "_commit": f"v{version}"}
    kept = [line for line in path.read_text().splitlines() if line.split(":")[0] not in replacements]
    header = [line for line in kept if line.startswith("#")]
    body = [line for line in kept if not line.startswith("#")]
    path.write_text("\n".join([*header, *(f"{k}: {v}" for k, v in replacements.items()), *body]) + "\n")


def generate(template: Template, dest: Path, answers: dict, *, unsafe: bool = False,
             copy=copier.run_copy, run=subprocess.run, version: str | None = None) -> Generated:
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise NewProjectError(f"{dest} already exists and is not empty.")
    existed = dest.exists()
    try:
        with local.env(**_GIT_ENV):  # Copier starts its git through plumbum's `local`, not os.environ
            copy(template.source, str(dest), data=answers | template.preset | _pin(template, version),
                 defaults=True, unsafe=unsafe, quiet=True)
        _refuse_dot_git(dest)
        if template.shipped and version:
            rewrite_answers(dest, version)
    except copier.errors.UnsafeTemplateError as error:
        _clean(dest, existed)
        raise NeedsTrust(template.source) from error
    except NewProjectError:
        _clean(dest, existed)
        raise
    except Exception as error:
        _clean(dest, existed)
        raise NewProjectError(f"Could not generate from {template.source}: {error}") from error
    return Generated(dest, _first_commit(dest, template.title, run))


def _refuse_dot_git(dest: Path) -> None:
    """A .git made by a template could carry hooks or config that our git calls would run untrusted."""
    if os.path.lexists(dest / ".git"):
        raise NewProjectError("The template created a .git folder; refused.")


def _pin(template: Template, version: str | None) -> dict:
    return {"prism_ref": f"v{version}"} if template.shipped and version else {}


def _clean(dest: Path, existed: bool) -> None:
    """Best effort: an error here must not hide the failure that led to it."""
    try:
        if not existed:
            shutil.rmtree(dest, ignore_errors=True)
            return
        for child in dest.iterdir():
            shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
    except OSError:
        return


def _first_commit(dest: Path, title: str, run) -> str:
    git = ["git", *_GIT_SAFE, "-C", str(dest)]
    run = functools.partial(run, env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1"})
    try:
        run([*git, "init", "-b", "main"], check=True, capture_output=True)
        run([*git, "add", "--", "."], check=True, capture_output=True)
        identity = [] if _has_identity(dest, run) else _IDENTITY
        run([*git, *identity, "commit", "-m", f"Start from the {title} template"], check=True, capture_output=True)
    except FileNotFoundError:
        return "git is not installed: no first commit"
    except subprocess.CalledProcessError:
        return "git failed: no first commit"
    return ""


def _has_identity(dest: Path, run) -> bool:
    result = run(["git", *_GIT_SAFE, "-C", str(dest), "config", "user.email"], capture_output=True, text=True)
    return bool(result.stdout.strip())


_ALIASES = {"gh:": "https://github.com/{}.git", "gl:": "https://gitlab.com/{}.git"}


def clone_url(source: str) -> str:
    """The URL git clones for a Copier source: gh:owner/repo and gl:owner/repo expand as in Copier."""
    for prefix, pattern in _ALIASES.items():
        if source.startswith(prefix):
            return pattern.format(source.removeprefix(prefix).removesuffix(".git"))
    return source


def fetch_questions(source: str, preset: dict, run=subprocess.run) -> list[Question] | None:
    """The questions of an online template: a shallow clone into a temporary folder that is
    removed afterwards. None when its copier.yml cannot be shown; NewProjectError when the clone fails."""
    git = ["git", *_GIT_SAFE, "clone", "--depth", "1", "--quiet"]
    env = {**os.environ, **_GIT_ENV, "GIT_TERMINAL_PROMPT": "0"}
    with tempfile.TemporaryDirectory(prefix="candide-template-") as folder:
        try:
            run([*git, "--", clone_url(source), folder], check=True, capture_output=True, text=True, env=env)
        except FileNotFoundError as error:
            raise NewProjectError("git is not installed: cannot read the template") from error
        except subprocess.CalledProcessError as error:
            last = (error.stderr or "").strip().splitlines()[-1:] or ["git clone failed"]
            raise NewProjectError(f"Could not read {source}: {last[0]}") from error
        return load_questions(Path(folder) / "copier.yml", preset)
