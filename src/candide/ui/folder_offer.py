"""The offer to open one of the PlatformIO projects of a folder that is none itself: a collection of examples, or a firmware beside other
things. Each is built from its own folder. Logic thread. Held by the window, `w`."""

from __future__ import annotations

from candide.core.workspace import is_vendored
from candide.ui.offers import Offer

KEY = "folder"
_FILE = "/platformio.ini"


class FolderOffer:
    def __init__(self, window):
        self.w = window
        self._folders: list[str] = []

    def files_changed(self) -> None:
        w = self.w
        self._folders = sorted(path.removesuffix(_FILE) for path in w.core.workspace.files() if path.endswith(_FILE) and not is_vendored(path))
        if not self._folders or w._meson.system is not None:
            w._offers.withdraw(KEY)
        elif len(self._folders) == 1:
            only = self._folders[0]
            w._offers.make(Offer(KEY, f"{only} is a PlatformIO project, built from its own folder.", f"Open {only} in its own window", self._open(only)))
        else:
            text = f"This folder has {len(self._folders)} PlatformIO projects, each built from its own folder: which one do you open?"
            w._offers.make(Offer(KEY, text, "Choose\u2026", self.choose))

    def choose(self) -> None:
        self.w._quick.choose([(folder, self._open(folder)) for folder in self._folders], "Open which project, in a window of its own?")

    def _open(self, folder: str):
        return lambda: self.w._new_project.launch(self.w.core.workspace.root / folder)
