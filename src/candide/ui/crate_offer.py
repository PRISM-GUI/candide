"""The offer to choose which of the crates of a folder is built, and Build > Crate\u2026 Logic thread. Held by the window, `w`."""

from __future__ import annotations

import functools

from candide.ui.offers import Offer

KEY = "crate"
_OFFER = "This folder has {count} Rust crates, each built alone: which one do you build?"
_BUTTON = "Choose\u2026"
_FILE = "/Cargo.toml"


class CrateOffer:
    def __init__(self, window):
        self.w = window
        self._crates: list[str] = []
        self._chosen = False  # since the folder is open: it is built once it opens again

    @property
    def there(self) -> bool:
        """Several crates of Rust, each built alone: one of them is the one built."""
        return len(self._crates) > 1

    def files_changed(self) -> None:
        """The project has several crates, each built alone: the offer says which one is built, while none is."""
        self._crates = self._listed()
        if self.there and self.w._meson.system is None and not self._chosen:
            self.w._offers.make(Offer(KEY, _OFFER.format(count=len(self._crates)), _BUTTON, self.choose))
        else:
            self.w._offers.withdraw(KEY)

    def choose(self) -> None:
        """Which crate is built, among those there are."""
        self.w._quick.choose(
            [(path.removesuffix(_FILE), functools.partial(self._use, path)) for path in self._crates], "Build which crate?"
        )

    def _listed(self) -> list[str]:
        """The crates of the project, when it has several: its plugin says so with `cargo.crates`."""
        known = {info.name for info in self.w.core.commands.list()}
        return list(self.w.core.commands.run("cargo.crates")) if "cargo.crates" in known else []

    def _use(self, path: str) -> None:
        self.w._run_command("cargo.use_crate", path=path).add_done_callback(lambda done: self.w._post(lambda: self._used(done)))

    def _used(self, done) -> None:
        if done.cancelled() or done.exception() is not None:
            return  # the status bar says why
        self._chosen = True
        self.files_changed()
        if not self.w.reopen():
            self.w.offer_reopen("The crate is chosen: this folder builds it once it opens again.")
