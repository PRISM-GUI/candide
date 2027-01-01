"""Generate a project from a template with Copier, then make its first commit."""

from __future__ import annotations

import dataclasses
import contextlib
import functools
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import yaml
from packaging.version import InvalidVersion, Version
from plumbum import local

from candide.core.copier_form import Question, load_questions, questions_file
from candide.core.templates import Template
from candide.core.trust import Trust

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
ANSWERS = ".copier-answers.yml"
_COPY_LOCK = threading.Lock()  # `local.env` changes one environment for the whole process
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
    except (RuntimeError, ValueError, OSError) as error:
        raise NewProjectError(f"Not a usable folder: {text.strip()}") from error


def _release_tag(version: str | None) -> str | None:
    """`v<version>` for a plain release; None for a dev, local or pre-release version: no such tag."""
    return f"v{version}" if version and re.fullmatch(r"\d+(\.\d+)*", version) else None


def _set_answers(dest: Path, replacements: dict[str, str | None]) -> None:
    """None: the answer goes."""
    path = dest / ANSWERS
    kept = [line for line in path.read_text().splitlines() if line.split(":")[0] not in replacements]
    header = [line for line in kept if line.startswith("#")]
    body = [line for line in kept if not line.startswith("#")]
    path.write_text("\n".join([*header, *(yaml.safe_dump({k: v}, width=2**20).rstrip("\n") for k, v in replacements.items() if v is not None), *body]) + "\n")


def rewrite_answers(dest: Path, version: str | None) -> None:
    _set_answers(dest, {"_commit": _release_tag(version), "_src_path": _PRISM_SOURCE})


def local_folder(source: str) -> Path | None:
    folder = Path(source).expanduser()
    return folder if folder.is_dir() else None


@contextlib.contextmanager
def _without_dot_git(folder: Path):
    """Copier runs git inside a template that is a repository, and git runs what that repository's
    config says (clean filters...): an untrusted template is given to Copier as a plain copy."""
    with tempfile.TemporaryDirectory(prefix="candide-template-") as parent:
        copy = Path(parent) / "template"
        shutil.copytree(folder, copy, symlinks=True, ignore=shutil.ignore_patterns(".git"))
        yield copy


def _source_for(template: Template, unsafe: bool, stack: contextlib.ExitStack) -> str:
    folder = None if template.shipped or unsafe else local_folder(template.source)
    return template.source if folder is None else str(stack.enter_context(_without_dot_git(folder)))


def _copy(*args, **keywords) -> None:
    import copier  # here: a window opens without a template, and Copier takes half a second to import

    copier.run_copy(*args, **keywords)


def folder_name(name: str) -> str:
    """One folder's name: a template proposes it, and must not lead elsewhere (`..`, `/x`, `C:x`, `\\\\computer\\share`)."""
    return re.sub(r'[/\\:*?"<>|\x00-\x1f]+', "_", name).strip(" .") or "project"


def _is_content(path: Path) -> bool:
    """Not what Candide itself keeps in a folder it has open."""
    return path.name != ".candide"


def taken(dest: Path) -> str:
    """Why no project can be made there; "" when one can."""
    try:
        if dest.exists() and (not dest.is_dir() or any(map(_is_content, dest.iterdir()))):
            return f"{dest} already exists and is not empty."
    except OSError as error:
        return f"{dest} cannot be read: {error.strerror or error}"
    return ""


def generate(template: Template, dest: Path, answers: dict, *, unsafe: bool = False,
             copy=_copy, run=subprocess.run, version: str | None = None) -> Generated:
    if why := taken(dest):
        raise NewProjectError(why)
    from_elsewhere = not (template.shipped or unsafe)
    asked = from_elsewhere and _ask_about(dest)
    from copier.errors import UnsafeTemplateError

    existed = dest.exists()
    try:
        with contextlib.ExitStack() as stack:
            source = _source_for(template, unsafe, stack)
            with _COPY_LOCK, local.env(**_GIT_ENV):  # Copier starts its git through plumbum's `local`, not os.environ
                copy(source, str(dest), data=answers | template.preset | _pin(template, version),
                     defaults=True, unsafe=unsafe, quiet=True)
        _refuse_dot_git(dest)
        note = _record_source(dest, template, version)
        if from_elsewhere:  # again: another one made there at once, and refused, has taken the question back
            _ask_about(dest)
    except UnsafeTemplateError as error:
        _undo(dest, existed, asked)
        raise NeedsTrust(template.source) from error
    except NewProjectError:
        _undo(dest, existed, asked)
        raise
    except Exception as error:
        _undo(dest, existed, asked)
        raise NewProjectError(f"Could not generate from {template.source}: {error}") from error
    return Generated(dest, " ".join(filter(None, [note, _first_commit(dest, template.title, run)])))


def _ask_about(dest: Path) -> bool:
    """Even inside a trusted folder: what the template puts there comes from elsewhere. Before it is there, so that
    a generation cut short leaves nothing trusted; an older answer about that folder was for what it held then.
    False when it was to be asked about already."""
    try:
        already = Trust().asks_about(dest)
        Trust().ask_about(dest)
    except (ValueError, OSError) as error:
        raise NewProjectError(str(error)) from error
    return not already


def _undo(dest: Path, existed: bool, asked: bool) -> None:
    _clean(dest, existed)
    if asked and not taken(dest):
        with contextlib.suppress(ValueError, OSError):  # asked about once too often, then
            Trust().nothing_came(dest)


def _record_source(dest: Path, template: Template, version: str | None) -> str:
    """The answers file names the template the user chose, not a wheel's site-packages or a temporary copy.
    Returns a note for the user when the file is left alone."""
    answers = dest / ANSWERS
    if answers.is_symlink():  # an untrusted template could point it at any file the user can write
        return f"{ANSWERS} is a symlink: left as the template made it."
    if not answers.is_file():
        return ""
    if template.shipped:
        rewrite_answers(dest, version)
    elif folder := local_folder(template.source):
        _set_answers(dest, {"_src_path": str(folder)})
    return ""


def _refuse_dot_git(dest: Path) -> None:
    """A .git made by a template could carry hooks or config that our git calls would run untrusted."""
    if os.path.lexists(dest / ".git"):
        raise NewProjectError("The template created a .git folder; refused.")


def _pin(template: Template, version: str | None) -> dict:
    return {"prism_ref": _release_tag(version) or "main"} if template.shipped and template.preset else {}  # a PRISM app's


def _clean(dest: Path, existed: bool) -> None:
    """Best effort: an error here must not hide the failure that led to it."""
    try:
        if not existed:
            shutil.rmtree(dest, ignore_errors=True)
            return
        for child in filter(_is_content, dest.iterdir()):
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


def user_name(run=subprocess.run) -> str:
    """As git signs the user's commits; "" when it is not told, or git is missing."""
    try:
        return run(["git", "config", "--global", "user.name"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, UnicodeDecodeError, subprocess.TimeoutExpired):
        return ""


_ALIASES = {"gh:": "https://github.com/{}.git", "gl:": "https://gitlab.com/{}.git"}


def clone_url(source: str) -> str:
    """The URL git clones for a Copier source: gh:owner/repo, gl:owner/repo and git+URL are read as in Copier."""
    for prefix, pattern in _ALIASES.items():
        if source.startswith(prefix):
            return pattern.format(source.removeprefix(prefix).removesuffix(".git"))
    return source.removeprefix("git+")


def newest_release(source: str, run=subprocess.run) -> str | None:
    """The tag Copier makes a project from; None when the template has no release: from its newest commit then."""
    said = _ask_git(source, ["ls-remote", "--tags", "--refs", "--", _url(source)], run)
    tags = [line.partition("\trefs/tags/")[2] for line in said.splitlines()]
    releases = [(version, tag) for tag in tags if (version := _version_of(tag)) and not version.is_prerelease]
    return max(releases)[1] if releases else None


def _version_of(tag: str) -> Version | None:
    try:
        return Version(tag)
    except InvalidVersion:
        return None


def fetch_questions(source: str, preset: dict, run=subprocess.run) -> list[Question] | None:
    """The questions of the release a project is made from: a shallow clone into a temporary folder that is
    removed afterwards. None when its copier.yml cannot be shown; NewProjectError when git fails."""
    release = newest_release(source, run)
    chosen = ["--branch", release] if release else []
    with tempfile.TemporaryDirectory(prefix="candide-template-") as folder:
        _ask_git(source, ["clone", "--depth", "1", "--quiet", *chosen, "--", _url(source), folder], run)
        return load_questions(questions_file(Path(folder)), preset)


def _url(source: str) -> str:
    url = clone_url(source)
    if url.startswith("-"):  # git, or Copier's git, would read it as an option
        raise NewProjectError(f"Not a template: {source}")
    return url


def _ask_git(source: str, asked: list[str], run) -> str:
    env = {**os.environ, **_GIT_ENV, "GIT_TERMINAL_PROMPT": "0"}
    try:
        return run(["git", *_GIT_SAFE, *asked], check=True, capture_output=True, text=True, env=env).stdout
    except FileNotFoundError as error:
        raise NewProjectError("git is not installed: cannot read the template") from error
    except subprocess.CalledProcessError as error:
        last = (error.stderr or "").strip().splitlines()[-1:] or [f"git {asked[0]} failed"]
        raise NewProjectError(f"Could not read {source}: {last[0]}") from error
