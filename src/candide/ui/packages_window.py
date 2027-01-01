"""The Python panel: the project's environment and its packages. One is added, updated or removed there, and
the project's files follow."""

from __future__ import annotations

import webbrowser
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

from candide.core.python_env import PythonProject
from candide.core.python_packages import PROJECT, Package, canonical
from candide.core.trust import Trust
from candide.ui import panel_icons
from candide.ui.clipboard import copy_text

PANEL = "python"
THE_PROJECT = "To the project"
_COLUMNS = (("Package", 116), ("Version", 62), ("Newest", 62), ("Asked by", 110))
_REMOVE, _PAGE, _COPY = "Remove", "Open its page on PyPI", "Copy its name"
_ASKED_FOR = 4  # places or packages named in a cell


class PackageTable:
    """What prism.table_field reads."""

    def __init__(self) -> None:
        self.packages: list[Package] = []
        self._cells: list[tuple[str, ...]] = []

    def show(self, packages: list[Package], newest: dict[str, str]) -> None:
        self.packages, self._cells = packages, [cells(package, newest) for package in packages]

    def column_count(self) -> int:
        return len(_COLUMNS)

    def row_count(self) -> int:
        return len(self._cells)

    def header(self, col: int) -> str:
        return _COLUMNS[col][0]

    def column_width(self, col: int) -> float:
        return _COLUMNS[col][1]

    def cell_text(self, row: int, col: int) -> str:
        return self._cells[row][col] if row < len(self._cells) else ""


def cells(package: Package, newest: dict[str, str]) -> tuple[str, ...]:
    return package.name, package.version or "missing", newest.get(canonical(package.name), ""), _asked_by(package)


def _asked_by(package: Package) -> str:
    if package.asked:
        return ", ".join("project" if place == PROJECT else place for place in package.asked)
    names = package.needed_by
    more = f" and {len(names) - _ASKED_FOR} more" if len(names) > _ASKED_FOR else ""
    return ", ".join(names[:_ASKED_FOR]) + more


def _places(project: PythonProject | None) -> list[str]:
    """Where a package can be written, the usual place first."""
    if project is None or project.declared or not project.files:
        return [THE_PROJECT, *(project.choices if project else ())]
    return sorted(project.files, key=lambda name: (name != "requirements.txt", name))


class PackagesSide:
    """Held by the window's PythonSide; its fields are `pk_*`."""

    def __init__(self, window, envs, python):
        self.w, self._envs, self._python = window, envs, python
        self._reader = ThreadPoolExecutor(1, thread_name_prefix="candide-packages")
        self._newest: dict[str, str] = {}
        w = window
        w.pk_change.observe(lambda _clicks: python.show())
        w.pk_choose.observe(lambda _clicks: python.choose())
        w.pk_add.observe(lambda _clicks: self._add())
        w.pk_name.on_submit(lambda _text: self._add())
        w.pk_newer.observe(lambda _clicks: self._look_for_newer())
        w.pk_menu.on_open(self._menu)
        w.pk_menu.on_choice(self._chosen)
        w.core.panels.add(PANEL, "Python", self.build, area="right", icon=panel_icons.PACKAGES)

    def close(self) -> None:
        self._reader.shutdown(wait=False, cancel_futures=True)

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(lambda: (vb.widget(w.pk_environment), vb.spacer(), vb.widget(w.pk_choose), vb.widget(w.pk_change))),
                vb.enabled_if(
                    w.pk_idle,
                    lambda: vb.vstack(
                        lambda: (
                            vb.hstack(w.pk_name, w.pk_add),
                            vb.visible_if(w.pk_places, lambda: vb.widget(w.pk_place)),
                        )
                    ),
                ),
                vb.table(w.pk_rows, filter=True, stretch=0),
                vb.context_menu(w.pk_menu),
                vb.hstack(lambda: (vb.enabled_if(w.pk_idle, lambda: vb.widget(w.pk_newer)), vb.widget(w.pk_said))),
            )
        )

    def refresh(self) -> None:
        """Logic thread: the environment, or what is done in it, changed."""
        w, now, project = self.w, self._envs.current, self._envs.project()
        w.pk_environment.value = self._python.summary if now.python else "No environment"
        w.pk_change.text = "Make it again\u2026" if now.python else "Make one\u2026"
        w.pk_idle.value = now.python is not None and not self._envs.making
        places = _places(project)
        if w.pk_place.options != places:
            w.pk_place.options, w.pk_place.value = places, places[0]
        w.pk_places.value = len(places) > 1
        if not self._envs.making:
            self._ask(self._reader.submit, self._installed, then=self._show)

    def _installed(self) -> list[Package]:
        self.w.core.settled.wait()
        return self._envs.packages.installed()

    def _show(self, packages: list[Package]) -> None:
        there = {canonical(package.name): package.version for package in packages}
        self._newest = {name: version for name, version in self._newest.items() if there.get(name, version) != version}
        self.w.pk_source.show(packages, self._newest)
        self.w.pk_rows.refresh()

    def _ask(self, submit: Callable[..., Future], work: Callable, *args: object, then: Callable) -> Future:
        def answered(done: Future) -> None:
            if not done.cancelled():
                self.w._post(lambda: self._answered(done, then))

        asked = submit(work, *args)
        asked.add_done_callback(answered)
        return asked

    def _answered(self, done: Future, then: Callable) -> None:
        if self.w._closed:
            return
        if (error := done.exception()) is not None:
            self.w.pk_said.value = str(error)
        else:
            then(done.result())

    def _change(self, doing: str, work: Callable, *args: object) -> None:
        self._trusted_or_said(lambda: self._go(doing, work, *args))

    def _go(self, doing: str, work: Callable, *args: object) -> None:
        self.w.pk_said.value = f"{doing}\u2026"
        self.w._rings.follow(PANEL, self._ask(self._python.submit, work, *args, then=lambda said: setattr(self.w.pk_said, "value", said)))

    def _trusted_or_said(self, go: Callable[[], None]) -> None:
        if Trust().trusts(self._envs.root):
            go()
        else:
            self.w.pk_said.value = "Installing a package runs its code: trust the folder first"

    def _add(self) -> None:
        w, typed = self.w, self.w.pk_name.value.strip()
        if not typed:
            w.pk_said.value = "Type a package's name first"
            return
        place = w.pk_place.value
        self._change(f"Adding {typed}", self._envs.packages.add, typed, "" if place == THE_PROJECT else place)
        w.pk_name.value = ""

    def _look_for_newer(self) -> None:
        self.w.pk_said.value = "Asking for the newest versions\u2026"
        self.w._rings.follow(PANEL, self._ask(self._reader.submit, self._envs.packages.newest, then=self._found_newer))

    def _found_newer(self, newest: dict[str, str]) -> None:
        self._newest = newest
        self.w.pk_said.value = f"{len(newest)} have a newer version" if newest else "Every package is at its newest version"
        self._show(self.w.pk_source.packages)

    def _package(self) -> Package | None:
        rows, packages = self.w.pk_rows.selection, self.w.pk_source.packages
        return packages[rows[0]] if rows and rows[0] < len(packages) else None

    def _menu(self) -> list[str] | None:
        package = self._package()
        if package is None:
            return None
        change = [_REMOVE] if package.version else []
        return [self._update_item(package), *change, "-", _PAGE, _COPY]

    def _update_item(self, package: Package) -> str:
        if not package.version:
            return "Install"
        newest = self._newest.get(canonical(package.name))
        return f"Update to {newest}" if newest else "Update"

    def _chosen(self, label: str) -> None:
        package = self._package()
        if package is None:
            return
        name = package.name
        if label == _REMOVE:
            self._change(f"Removing {name}", self._envs.packages.remove, name)
        elif label == _PAGE:
            webbrowser.open(f"https://pypi.org/project/{canonical(name)}/")
        elif label == _COPY:
            copy_text(name)
        else:
            self._change(f"Updating {name}" if package.version else f"Installing {name}", self._envs.packages.update, name)
