"""What this project and Candide need on this computer, for the Set Up window and for agents."""

from __future__ import annotations

import dataclasses
import logging
import pathlib
from collections import Counter

from candide.core import project_update, setup, template_guide
from candide.core.build_system import build_system, languages_it_is_about
from candide.core.core import Core
from candide.core.new_project import NeedsTrust, NewProjectError
from candide.core.python_env import read_project
from candide.core.python_folder import python_folder
from candide.core.templates import TemplateStore
from candide.core.trust import Trust
from candide.core.workspace import is_vendored
from candide.plugins.github import GitHub

_LOGGER = logging.getLogger(__name__)


_A_PART = 0.1  # of the project's sources: with fewer files, it does well without the language's server


def languages_of(core: Core) -> Counter[str]:
    """How many files the project has of each language it is written in."""
    paths = (path for path in core.own_files() if not is_vendored(path))
    kinds = Counter(pathlib.PurePath(path).suffix or path for path in paths)
    found: Counter[str] = Counter()
    for suffix, files in kinds.items():
        if language := core.languages.code_for_path(f"a{suffix}"):
            found[language.name] += files
    return found


def project_checks(core: Core) -> list[setup.Check]:
    """Runs programs: not on a window's thread."""
    root, trusted = core.workspace.root, Trust().trusts(core.workspace.root)
    written_in = languages_of(core)
    found = setup.checks(
        [core.languages.get(name) for name in sorted(written_in)],
        few={name for name, files in written_in.items() if files < _A_PART * written_in.total()} - languages_it_is_about(core),
        build=build_system(core),
        python=read_project(python_folder(root)) is not None,
        on_github=trusted and GitHub(root).on_github(),
        project=root,
        trusted=trusted,
    )
    if core.settings.current.neovim:
        found.append(setup.neovim(root))
    return setup.in_order([*found, *(check for looks in core.tool_checks for check in _of_plugin(looks))])


_NEEDS = {"fpga": setup.for_fpga, "microcontroller": setup.for_microcontrollers, "mcu": setup.for_microcontrollers}
_BUILDS = {"cmake": "cmake", "make": "make", "rust": "cargo", "cargo": "cargo", "go": "go"}
_LANGUAGES = {"cmake": "cpp", "make": "cpp", "cargo": "rust", "c": "cpp", "c++": "cpp"}


def checks_for(core: Core, need: str) -> list[setup.Check]:
    """What such work takes, whatever the project holds today. Runs programs, as `project_checks`."""
    asked, root = need.strip().lower(), core.workspace.root
    if asked in _NEEDS:
        return setup.in_order(_NEEDS[asked](root))
    language = core.languages.get(_LANGUAGES.get(asked, asked))
    if language is None:
        known = sorted({*_NEEDS, *_BUILDS, *_LANGUAGES, *(each.name for each in core.languages.all() if not each.aside)})
        raise ValueError(f"{need!r} is not known; ask for one of: {', '.join(known)}")
    return setup.in_order(setup.for_work([language], build=_BUILDS.get(asked), python=language.name == "python", project=root))


def _of_plugin(looks) -> list[setup.Check]:
    try:
        return looks()
    except Exception:  # a plugin's mistake does not hide the other tools
        _LOGGER.exception("a plugin's checks failed")
        return []


def add_command(core: Core) -> None:
    @core.commands.command("project.tools")
    def tools(need: str = "") -> list[dict]:
        """What this project needs on this computer: whether each tool is there, and how to get one that is not. Ask it before you download or
        install a tool. `need`: work the project has no file of yet, as "fpga", "microcontroller", "cmake", "python", "rust"."""
        return [_told(check) for check in (checks_for(core, need) if need.strip() else project_checks(core))]


def add_templates_command(core: Core) -> None:
    @core.commands.command("project.templates")
    def templates() -> str:
        """What project.new can start a project from: each template's questions, the answers they take and their defaults."""
        return template_guide.guide()


def add_update_command(core: Core) -> None:
    @core.commands.command("project.update", mutating=True)
    def update() -> dict:
        """Brings a project made from a template (File > New Project…, or Copier) up to the template's newest release. The
        user's changes are kept; where both changed the same lines, the file holds both between <<<<<<< and >>>>>>>.
        Nothing is committed: the files changed show in the Git panel."""
        if not Trust().trusts(core.workspace.root):
            raise NewProjectError("The project's folder is not trusted")
        try:
            done = project_update.update(core.workspace.root, TemplateStore().is_trusted)
        except NeedsTrust as error:
            raise NewProjectError(f"{error} is not trusted: only the user grants that, in File > Update from Template") from error
        return {**dataclasses.asdict(done), "said": said_of(done)}


def said_of(done: project_update.Updated) -> str:
    if not done.changed:
        return f"nothing new since {done.after or 'it was made'}"
    files = f"{len(done.changed)} file{'' if len(done.changed) == 1 else 's'} changed"
    clash = f", {len(done.conflicts)} to settle by hand: {', '.join(done.conflicts)}" if done.conflicts else ""
    return f"now at {done.after}, {files}{clash}"


def _told(check: setup.Check) -> dict:
    said = {"tool": check.title, "for": check.why}
    if not check.missing:
        return {**said, "found": check.found} | ({"note": check.note} if check.note else {})
    return {**said, "missing": check.problem, "needed": check.needed, "get": setup.how(check.fix)}
