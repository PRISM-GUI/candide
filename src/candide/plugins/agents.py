from pathlib import Path

from candide.agents.history import History
from candide.agents.sessions import Sessions
from candide.agents.workers import Workers
from candide.core.core import Core
from candide.core.trust import Trust


def activate(core: Core):
    root = Path(core.workspace.root).resolve()
    if not Trust().trusts(root):
        return None
    if _inside_worktrees(root):
        return None
    sessions = Sessions(
        core,
        lambda session_id, event: None,
        lambda session_id, command, arguments, answer: answer(False),
        history=History(core.persist_dir / "agents.json" if core.persist_dir else None),
    )
    core.agents = sessions
    core.commands.command("agents.list")(lambda: _list(sessions))
    Workers(core, sessions)
    return lambda: _teardown(core, sessions)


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
