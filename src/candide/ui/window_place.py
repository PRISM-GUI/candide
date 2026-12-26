"""How large the windows open the first time, and where the size and the place the user leaves one with are kept."""

from __future__ import annotations

from candide.core.trust import user_state

WIDTH, HEIGHT = 1280, 800
MANAGER = {"width": 1100, "height": 760}


def of_project() -> dict[str, object]:
    """The same for every project: the last window closed says it. For prism.run()."""
    return {"width": WIDTH, "height": HEIGHT, "remember": user_state() / "window.json"}


def of_start() -> dict[str, object]:
    return {"width": 960, "height": 680, "remember": user_state() / "start_window.json"}
