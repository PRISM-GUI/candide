"""Whether Candide starts for the first time on this computer: it then says where the look and the keys are chosen."""

from __future__ import annotations

from candide.core.recent import RecentFolders
from candide.core.trust import user_settings


def is_first() -> bool:
    """No folder was ever opened, and nothing was ever chosen."""
    return not ((user_settings() / "settings.toml").exists() or RecentFolders().file.exists())
