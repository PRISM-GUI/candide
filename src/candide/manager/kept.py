"""What the manager's window keeps from one opening to the next, for the one process that has it."""

from __future__ import annotations

from dataclasses import dataclass

from candide.core.registry import Claim, claim
from candide.core.trust import user_state
from candide.manager.chat import Chat
from candide.manager.project_list import ManagerChoice, ProjectList


@dataclass(frozen=True)
class Kept:
    projects: ProjectList
    chat: Chat
    choice: ManagerChoice


def claim_kept() -> tuple[Claim, Kept]:
    """Taken when another manager has it. As slow as the disk of the user's home."""
    folder = user_state() / "manager"
    folder.mkdir(parents=True, exist_ok=True)
    held = claim(folder)
    try:
        return held, Kept(ProjectList(), Chat(), ManagerChoice(folder / "manager.json"))
    except BaseException:
        held.release()
        raise
