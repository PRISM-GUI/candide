"""What this project and Candide need on this computer, for the Set Up window and for agents."""

from __future__ import annotations

import dataclasses
import logging

from candide.core import project_update, setup
from candide.core.build_system import build_system
from candide.core.core import Core
from candide.core.new_project import NeedsTrust, NewProjectError
from candide.core.python_env import read_project
from candide.core.templates import TemplateStore
from candide.core.trust import Trust
from candide.plugins.github import GitHub

_LOGGER = logging.getLogger(__name__)


def project_checks(core: Core) -> list[setup.Check]:
    """Runs programs: not on a window's thread."""
    root, trusted = core.workspace.root, Trust().trusts(core.workspace.root)
    suffixes = {path.rpartition(".")[2] for path in core.workspace.files()}
    there = {language.name: language for suffix in suffixes if (language := core.languages.for_path(f"a.{suffix}"))}
    found = setup.checks(
        [there[name] for name in sorted(there)],
        build=build_system(core),
        python=read_project(root) is not None,
        on_github=trusted and GitHub(root).on_github(),
        project=root,
        trusted=trusted,
    )
    if core.settings.current.neovim:
        found.append(setup.neovim(root))
    return setup.in_order([*found, *(check for looks in core.tool_checks for check in _of_plugin(looks))])


def _of_plugin(looks) -> list[setup.Check]:
    try:
        return looks()
    except Exception:  # a plugin's mistake does not hide the other tools
        _LOGGER.exception("a plugin's checks failed")
        return []


def add_command(core: Core) -> None:
    @core.commands.command("project.tools")
    def tools() -> list[dict]:
        """What this project needs on this computer: whether each tool is there, and how the user gets one that is not."""
        return [_told(check) for check in project_checks(core)]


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
