"""Offers to fetch the submodules a clone left empty, and to move those a pull left behind."""

from __future__ import annotations

import re
from collections.abc import Iterable

from candide.core.setup import Typed
from candide.plugins.git_submodules import GitSubmodules, Submodules
from candide.ui.offers import Offer

MISSING, BEHIND, FAILED = "git.submodules", "git.submodules.behind", "git.submodules.failed"
_COMMAND = re.compile(r"\s-[cIo]")  # of a compiler: it names the folders of the project, there or not
_BY_HAND = "git submodule update --init --recursive"  # where git may ask for a password


class SubmodulesOffer:
    """Logic thread. Held by the Git side, `side`."""

    def __init__(self, window, side):
        self.w, self._side = window, side
        self._git: GitSubmodules | None = None
        self._seen = Submodules()
        self._busy = False
        self._left: frozenset[str] = frozenset()  # behind, and the user said not now

    def read(self) -> Submodules:
        """On git's thread."""
        if self._git is None:
            self._git = GitSubmodules(self._side.git)
        return self._git.now()

    def now(self, seen: Submodules) -> None:
        self._seen = seen
        if self._busy:
            return
        offers = self.w._offers
        if seen.missing:
            offers.make(Offer(MISSING, _missing_text(seen.missing), "Fetch them" if len(seen.missing) > 1 else "Fetch it", self._update, first=True))
        else:
            offers.withdraw(MISSING)
            offers.withdraw(FAILED)
        if set(seen.behind) - self._left:
            offers.make(Offer(
                BEHIND, _behind_text(seen.behind), "Update them" if len(seen.behind) > 1 else "Update it", self._update, "Not now", kept=False,
                refuse=lambda: setattr(self, "_left", frozenset(seen.behind)), first=True,
            ))
        else:
            offers.withdraw(BEHIND)

    def that_brings(self, library: str) -> str:
        """The one left empty that has the library, by its folder's name; "" when none does."""
        wanted = library.partition("/")[0].lower()
        return next((path for path in self._seen.missing if path.rpartition("/")[2].lower() == wanted), "")

    def named_in(self, lines: Iterable[str]) -> str:
        """The one left empty whose folder a build stopped on, as CMake does: "does not contain a CMakeLists.txt file"."""
        said = [f" {line.strip()} " for line in lines if not _COMMAND.search(line)] if self._seen.missing else []
        return next((path for line in said for path in self._seen.missing if re.search(rf"[\s\"'/]{re.escape(path)}[\s\"',:;/]", line)), "")

    def _update(self) -> None:
        paths = [*self._seen.missing, *self._seen.behind]
        self._busy = True
        for key in (MISSING, BEHIND, FAILED):
            self.w._offers.withdraw(key)
        self.w.status.value = f"Fetching {_named(paths)}\u2026"
        future = self.w._installer.submit(self._git.update, paths)  # may take minutes: git's own thread goes on
        future.add_done_callback(lambda done: self.w._post(lambda: self._updated(done)))

    def _updated(self, future) -> None:
        self._busy = False
        if future.cancelled():
            return
        try:
            ok, said = future.result()
        except (RuntimeError, OSError) as error:
            ok, said = False, str(error)
        self.w.status.value = said
        self._side.refresh()
        if not ok:
            text = f"The submodules were not all fetched: {said}"
            self.w._offers.make(Offer(FAILED, text, "In a terminal", lambda: self.w._setup.do(Typed(_BY_HAND)), "Not now", kept=False, first=True))


def _named(paths) -> str:
    return f"the submodule {paths[0]}" if len(paths) == 1 else f"{len(paths)} submodules"


def _missing_text(paths) -> str:
    if len(paths) == 1:
        return f"This project keeps another one in {paths[0]} (a git submodule), which is not fetched yet: the build may need it."
    return f"This project keeps {len(paths)} others inside of it (git submodules), which are not fetched yet: the build may need them."


def _behind_text(paths) -> str:
    if len(paths) == 1:
        return f"The project now asks for another commit of its submodule {paths[0]}."
    return f"The project now asks for other commits of {len(paths)} of its submodules."
