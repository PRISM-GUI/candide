from pathlib import Path

from candide.agents.history import History
from candide.agents.sessions import Sessions
from candide.agents.workers import Workers
from candide.core.core import Core
from candide.core.trust import Trust
from candide.plugins import fpga_suite
from candide.plugins.project_setup import add_command, add_templates_command, add_update_command


def activate(core: Core):
    root = Path(core.workspace.root).resolve()
    if _inside_worktrees(root):
        # Its agent starts sub-agents through the project's sessions: they are reviewed and merged there.
        if core.host is not None and core.host.workers is not None:
            core.host.workers.serve(core)
            _add_tools_commands(core)
        return None
    if not Trust().trusts(root):
        return None
    sessions = Sessions(
        core,
        history=History(core.persist_dir / "agents.kept" if core.persist_dir else None),
    )
    core.agents = sessions
    core.commands.command("agents.list")(lambda: _list(sessions))
    _add_tools_commands(core)
    add_update_command(core)
    add_templates_command(core)
    Workers(core, sessions)
    return lambda: _teardown(core, sessions)


def _add_tools_commands(core: Core) -> None:
    add_command(core)
    fpga_suite.add_command(core)


def _inside_worktrees(root: Path) -> bool:
    for folder in (root, *root.parents):
        if folder.name == "worktrees" and folder.parent.name == ".candide":
            return True
    return False


def _list(sessions: Sessions) -> str:
    lines = []
    for running in sessions.running():
        ended = " (ended)" if running.ended else ""
        branch = f" [{running.worktree.branch}]" if running.worktree else ""
        lines.append(
            f"{running.id}: {running.spec.name} ({running.place}){ended}{branch}"
        )
    for wt in sessions.leftovers():
        lines.append(f"leftover: {wt.name} [{wt.branch}]")
    return "\n".join(lines) if lines else "no agent sessions"


def _teardown(core: Core, sessions: Sessions) -> None:
    sessions.close()
    core.agents = None
