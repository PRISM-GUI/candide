"""Generate a project from a template with Copier, then make its first commit."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import copier
import copier.errors

from candide.core.templates import Template

_PRISM_SOURCE = "gh:PRISM-GUI/PRISM"
_IDENTITY = ["-c", "user.name=Candide", "-c", "user.email=candide@localhost"]


class NeedsTrust(Exception):
    """Copier refused the template: it runs commands."""


class NewProjectError(Exception):
    """The message is shown to the user."""


def destination(text: str) -> Path:
    return Path(text.strip()).expanduser().absolute().resolve()


def rewrite_answers(dest: Path, version: str) -> None:
    path = dest / ".copier-answers.yml"
    replacements = {"_src_path": _PRISM_SOURCE, "_commit": f"v{version}"}
    kept = [line for line in path.read_text().splitlines() if line.split(":")[0] not in replacements]
    header = [line for line in kept if line.startswith("#")]
    body = [line for line in kept if not line.startswith("#")]
    path.write_text("\n".join([*header, *(f"{k}: {v}" for k, v in replacements.items()), *body]) + "\n")


def generate(template: Template, dest: Path, answers: dict, *, unsafe: bool = False,
             copy=copier.run_copy, run=subprocess.run, version: str | None = None) -> Path:
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise NewProjectError(f"{dest} already exists and is not empty.")
    existed = dest.exists()
    try:
        copy(template.source, str(dest), data=answers | template.preset | _pin(template, version),
             defaults=True, unsafe=unsafe, quiet=True)
        if template.shipped and version:
            rewrite_answers(dest, version)
    except copier.errors.UnsafeTemplateError as error:
        _clean(dest, existed)
        raise NeedsTrust(template.source) from error
    except Exception as error:
        _clean(dest, existed)
        raise NewProjectError(f"Could not generate from {template.source}: {error}") from error
    _first_commit(dest, template.title, run)
    return dest


def _pin(template: Template, version: str | None) -> dict:
    return {"prism_ref": f"v{version}"} if template.shipped and version else {}


def _clean(dest: Path, existed: bool) -> None:
    if not existed:
        shutil.rmtree(dest, ignore_errors=True)
        return
    for child in dest.iterdir():
        shutil.rmtree(child) if child.is_dir() else child.unlink()


def _first_commit(dest: Path, title: str, run) -> None:
    git = ["git", "-C", str(dest)]
    try:
        run([*git, "init", "-b", "main"], check=True, capture_output=True)
        run([*git, "add", "--", "."], check=True, capture_output=True)
        identity = [] if _has_identity(dest, run) else _IDENTITY
        run([*git, *identity, "commit", "-m", f"Start from the {title} template"], check=True, capture_output=True)
    except (FileNotFoundError, subprocess.CalledProcessError):
        return


def _has_identity(dest: Path, run) -> bool:
    result = run(["git", "-C", str(dest), "config", "user.email"], capture_output=True, text=True)
    return bool(result.stdout.strip())
