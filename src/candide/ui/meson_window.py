"""The Meson, CMake or Cargo panel (options, targets, Meson's wraps, CMake's dependencies) and the popup that sets up a build folder."""

from __future__ import annotations

import fnmatch
import functools
import logging
import pathlib
from collections.abc import Callable

import prism

from candide.core import build_limit
from candide.core.build_system import NO_BUILD, SET_UP, TITLES, TOOLCHAINS, build_command, build_system
from candide.core.trust import Trust
from candide.ui.offers import Offer
from candide.ui.meson_panel import RUN_ITEM, dependency_rows, folder_summary, profile_said, target_menu, target_rows

_LOGGER = logging.getLogger(__name__)
BUILDTYPES = ["debug", "debugoptimized", "release", "plain"]
_PACKAGES = "node.packages"  # the offer to install them
_BUILD = "build.setup"  # the offer to set the build up
_NOT_SET_UP = "The build is not set up yet: until it is, C and C++ files may show errors that are not real."
_OUTDATED = "build.outdated"
_MEMORY = "build.memory"
_BUILD_FILES = {
    "meson": ("meson.build", "meson_options.txt", "meson.options", "*.wrap"),
    "cmake": ("CMakeLists.txt", "*.cmake"),
}
_WITHOUT_OPTIONS = ("go", "node")
_UNREAD = ": its options and targets show after a build from Candide"  # one made outside it was not asked for them
_PRESET_KINDS = (
    ("configure", "Set up", "cmake.setup_preset"),
    ("build", "Build", "cmake.build_preset"),
    ("test", "Test", "cmake.test_preset"),
)
_MACHINE_FILES = [("Machine files", "*.ini *.txt"), ("All files", "*")]
_TOOLCHAIN_FILES = [("Toolchain files", "*.cmake"), ("All files", "*")]


def _outdated_text(changed: list[str]) -> str:
    others = f" and {len(changed) - 1} more" if len(changed) > 1 else ""
    return f"{changed[0]}{others} changed after the build was set up: until it is again, C and C++ files may show old errors."


class MesonSide:
    """Held by the window, `w`: its meson_* and setup_* fields."""

    def __init__(self, window):
        self.w = window
        self._menu_target: str | None = None  # the one the menu was opened on
        self._shown_targets: tuple = ()  # as shown, for their right-click menu (row index -> target)
        self._buildtype = BUILDTYPES[0]
        self._left_old: frozenset[str] = frozenset()  # changed build files the user does not want to take in yet
        self._after_setup: Callable[[], object] | None = None  # what waits for the folder of the open form
        window.setup_by_meson.value = self.system != "cmake"
        if self.system == "cmake":
            window.setup_cross_title.value = "Toolchain file"
        window.meson_options_source.configure = self._configure_option
        window.meson_options.observe_selection(self._option_selected)
        window.meson_targets.observe_activate(window.meson_targets_source.activate)
        window.cmake_dependencies.observe_activate(window.cmake_dependencies_source.activate)
        window.meson_targets_menu.on_open(self._targets_menu_items)
        window.meson_targets_menu.on_choice(self._targets_menu_choice)
        window.setup_buildtype.observe(self._buildtype_changed)
        window.setup_add_native.observe(lambda _clicks: self._add_machine_files(window.setup_native))
        window.setup_add_cross.observe(lambda _clicks: self._add_machine_files(window.setup_cross))
        window.setup_template.observe(lambda _clicks: self._new_machine_file())
        window.meson_setup.observe(lambda _clicks: self.show_setup())
        window.meson_trust.observe(lambda _clicks: window._git.ask_trust())
        window.setup_go.observe(lambda _clicks: self._submit_setup())
        for field in (window.setup_name, window.setup_options):
            field.on_submit(lambda _text: self._submit_setup())
        window.setup_cancel.observe(lambda _clicks: setattr(window.setup_popup, "open", False))

    def build_panel(self, vb):
        vb.vstack(
            lambda: (
                vb.widget(self.w.meson_folder),
                vb.visible_if(self.w.meson_missing, lambda: vb.hstack(lambda: (vb.widget(self.w.meson_setup), vb.spacer()))),
                vb.visible_if(self.w.meson_untrusted, lambda: vb.hstack(lambda: (vb.widget(self.w.meson_trust), vb.spacer()))),
                vb.tabs(
                    self.w.meson_tabs,
                    [
                        *([("Options", self._build_options)] if self.system not in _WITHOUT_OPTIONS else []),
                        (
                            "Scripts" if self.system == "node" else "Targets",
                            lambda vb: vb.vstack(
                                lambda: (
                                    vb.tree(
                                        self.w.meson_targets, detail=False, filter=True
                                    ),
                                    vb.context_menu(self.w.meson_targets_menu),
                                )
                            ),
                        ),
                        *([("Wraps", self.w._wraps.build_tab)] if self.system == "meson" else []),
                        *([("Dependencies", self._build_dependencies)] if self.system == "cmake" else []),
                    ],
                ),
            )
        )

    def _build_options(self, vb) -> None:
        vb.vstack(
            lambda: (
                vb.table(self.w.meson_options, filter=True, stretch=0),
                vb.visible_if(self.w.meson_option_show, lambda: vb.widget(self.w.meson_option)),
            )
        )

    def _build_dependencies(self, vb) -> None:
        vb.vstack(
            lambda: (
                vb.tree(self.w.cmake_dependencies, detail=False, filter=True),
                vb.when_empty(self.w.cmake_dependencies_none),
            )
        )

    def _read_dependencies(self) -> None:
        """On a worker: a large project has hundreds of CMake files."""
        future = self.w._runner.submit(self.w.core.commands.run, "cmake.dependencies")
        future.add_done_callback(lambda done: self.w._post(lambda: self._show_dependencies(done)))

    def _show_dependencies(self, done) -> None:
        try:
            found = done.result()
        except Exception:  # a folder that went away: the rows stay
            _LOGGER.warning("cannot read the project's dependencies", exc_info=True)
            return
        self.w.cmake_dependencies_source.show_noted(
            dependency_rows(found), [functools.partial(self.w._go_to_line, each.path, each.line) for each in found]
        )
        self.w.cmake_dependencies_none.value = "No CMake file of the project downloads anything (FetchContent, CPM)"
        self.w.cmake_dependencies.refresh()

    def refresh(self) -> None:
        model = self.w.core.commands.run(self.command("model")) if self.system else None
        unread = self.system == "cmake" and model is not None and not model.options
        self.w.meson_folder.value = self._summary(model) + (_UNREAD if unread else "")
        self.w.meson_untrusted.value = self.wants_trust
        self.w.meson_missing.value = model is None and self.system is not None
        self.w.meson_options_source.show(model.options if model else ())
        self._shown_targets = model.targets if model else ()
        self.w.meson_targets_source.show_noted(
            target_rows(model) if model else [],
            [
                functools.partial(
                    self.w._run_command,
                    "run.target" if target.command else self.command("build_target"),
                    worker=self.w.core.builder,
                    target=target.name,
                )
                for target in (model.targets if model else ())
            ],
        )
        if self.system == "node":
            self._offer_packages()
        if self.system in SET_UP:
            self._offer_setup()
            self._offer_reconfigure()
        for handle in (self.w.meson_options, self.w.meson_targets):
            handle.refresh()
        self.w._wraps.refresh()
        if self.system == "cmake":
            self._read_dependencies()
        if self.w._tests is not None:
            self.w._tests.build_changed(model)
        if self.w._python is not None:
            self.w._python.check_build()

    def _offer_setup(self) -> None:
        if self.w.core.workspace.active_build is not None:
            self.w._offers.withdraw(_BUILD)
        elif Trust().trusts(self.w.core.workspace.root):
            self.w._offers.make(Offer(_BUILD, _NOT_SET_UP, "Set up\u2026", self.show_setup))

    def files_changed(self, paths) -> None:
        names = _BUILD_FILES.get(self.system, ())
        if any(fnmatch.fnmatchcase(pathlib.PurePosixPath(path).name, name) for path in paths for name in names):
            self._offer_reconfigure()

    def _offer_reconfigure(self) -> None:
        """Of itself it is done by the next build; the C and C++ files show the old errors until then."""
        changed = self.call("outdated") or []
        if not changed or self._left_old.issuperset(changed) or not Trust().trusts(self.w.core.workspace.root):
            self.w._offers.withdraw(_OUTDATED)
            return
        self.w._offers.make(Offer(
            _OUTDATED, _outdated_text(changed), "Configure again",
            lambda: self.w._run_command(self.command("reconfigure"), worker=self.w.core.builder),
            "Not now", kept=False, refuse=lambda: setattr(self, "_left_old", frozenset(changed)), first=True,
        ))

    def lacked_memory(self, again: Callable[[], object]) -> None:
        """After a build that ran out of memory; `again` starts it once more."""
        settings = self.w.core.settings
        if (fewer := build_limit.fewer(settings.current.build_jobs)) is None:
            return

        def build() -> None:
            settings.set("build_jobs", fewer)
            again()

        text = "The memory ran out while compiling: fewer files at once need less. Settings > \"Files compiled at once\" keeps it so."
        button = f"Build again, {build_limit.files_at_once(fewer)} at once"
        self.w._offers.make(Offer(_MEMORY, text, button, build, "Not now", kept=False, first=True))

    def _offer_packages(self) -> None:
        if not (command := self.w.core.commands.run("node.lacks")):
            self.w._offers.withdraw(_PACKAGES)
            return
        text = f"The packages that package.json asks for are not installed: {command}"
        self.w._offers.make(Offer(_PACKAGES, text, "Install them", lambda: self.w._run_command("node.install", worker=self.w.core.builder)))

    def _summary(self, model) -> str:
        if self.system not in TOOLCHAINS or model is None:
            return folder_summary(model)
        if self.wants_trust:
            return f"{TITLES[self.system]} runs programs that the project brings."
        if self.system == "go" and len(self.call("folders") or []) > 1:
            return f"The programs of the module {self.w.core.workspace.active_build.name}"
        return {"cargo": f"Builds {profile_said(model.folder.name)}", "go": "The project's programs", "node": "The scripts of package.json"}[self.system]

    @property
    def wants_trust(self) -> bool:
        """A toolchain's: it runs nothing in a folder the user does not trust."""
        return self.system in TOOLCHAINS and not Trust().trusts(self.w.core.workspace.root)

    def _option_selected(self, rows: list[int]) -> None:
        about = self.w.meson_options_source.about(rows[0]) if rows else ""
        self.w.meson_option.value, self.w.meson_option_show.value = about, bool(about)

    def _configure_option(self, name: str, value: str) -> None:
        # Posted: the table is still inside its edit when it calls this.
        self.w._post(
            lambda: self.w._run_command(
                self.command("configure"), worker=self.w.core.builder, name=name, value=value
            )
        )

    def _targets_menu_items(self) -> list[str] | None:
        row, targets = self.w.meson_targets.selected, self._shown_targets
        items = target_menu(targets, row)
        self._menu_target = targets[row].name if items else None  # the list may change while the menu is open
        return items

    def _targets_menu_choice(self, label: str) -> None:
        if label == RUN_ITEM and self._menu_target is not None:
            self.w._run_command("run.target", worker=self.w.core.builder, target=self._menu_target)

    @property
    def system(self) -> str | None:
        """One of TITLES, or None."""
        return build_system(self.w.core)

    def command(self, action: str) -> str:
        """The name of the project's own `build`, `test`..."""
        return build_command(self.w.core, action)

    def call(self, action: str):
        """What the build system answers, or None when the project has none."""
        if self.system is None:
            self.w.status.value = NO_BUILD
            return None
        return self.w.core.commands.run(self.command(action))

    def choose_preset(self) -> None:
        """CMake's: one to configure, build or test with."""
        rows = {
            f"{said}: {name}": (command, name)
            for kind, said, command in _PRESET_KINDS
            for name in self.w.core.commands.run("cmake.presets", kind=kind)
        }

        def chosen(row: str) -> None:
            command, name = rows[row]
            self.w._run_command(command, worker=self.w.core.builder, name=name)

        self.w._choose(list(rows), chosen, "Configure, build or test with which preset?")

    def model(self):
        return self.call("model")

    def build_setup(self, vb):
        vb.vstack(
            lambda: (
                vb.widget(self.w.setup_title),
                vb.hstack(self.w.setup_name, self.w.setup_buildtype),
                vb.visible_if(self.w.setup_by_meson, lambda: (
                    vb.hstack(self.w.setup_native_title, self.w.setup_add_native, self.w.setup_template),
                    vb.list(self.w.setup_native),
                )),
                vb.hstack(self.w.setup_cross_title, self.w.setup_add_cross),
                vb.list(self.w.setup_cross),
                vb.widget(self.w.setup_options),
                vb.hstack(lambda: (vb.spacer(), vb.widget(self.w.setup_cancel), vb.widget(self.w.setup_go))),
            )
        )

    def has_folder(self, then: Callable[[], object]) -> bool:
        """False, with the form that makes one, when there is nowhere to build yet; once it is made, `then` goes on
        with what was asked."""
        if self.wants_trust:
            self.w._git.ask_trust()
            return False
        if self.system not in SET_UP or self.model() is not None:
            return True
        self.show_setup(then)
        self.w.status.value = "Nothing is built yet: first choose how"
        return False

    def show_setup(self, then: Callable[[], object] | None = None) -> None:
        self._after_setup = then
        self.w.setup_buildtype.value = BUILDTYPES[0]
        self.w.setup_name.value = f"build-{BUILDTYPES[0]}"
        self.w.setup_native.replace_all([])
        self.w.setup_cross.replace_all([])
        self.w.setup_options.value = ""
        self.w.setup_popup.open = True
        self.w.setup_name.focus()

    def _buildtype_changed(self, buildtype) -> None:
        # The name follows the build type until the user names the folder themselves.
        if buildtype and self.w.setup_name.value == f"build-{self._buildtype}":
            self.w.setup_name.value = f"build-{buildtype}"
        self._buildtype = buildtype or self._buildtype

    def _add_machine_files(self, files) -> None:
        def chosen(paths, error) -> None:
            if error:
                self.w.status.value = f"Cannot choose a file: {error}"
            for path in paths:
                files.push(path)

        by_meson = self.system == "meson"
        prism.choose_files(
            chosen,
            kind="open_many" if by_meson else "open",
            title="Machine files" if by_meson else "Toolchain file",
            filters=_MACHINE_FILES if by_meson else _TOOLCHAIN_FILES,
        )

    def _new_machine_file(self) -> None:
        if "meson.machine_template" not in {
            info.name for info in self.w.core.commands.list()
        }:
            self.w.status.value = "Only Meson has machine files"
            return
        path = self.w.core.commands.run(
            "meson.machine_template", name=self.w.setup_name.value
        )
        self.w.setup_native.push(path)
        self.w._open(path)

    def _submit_setup(self) -> None:
        self.w.setup_popup.open = False
        made = self.w._run_command(
            self.command("setup"),
            worker=self.w.core.builder,
            name=self.w.setup_name.value.strip(),
            buildtype=self.w.setup_buildtype.value or BUILDTYPES[0],
            native_files=self.w.setup_native.to_list(),
            cross_files=self.w.setup_cross.to_list(),
            options=self.w.setup_options.value.split(),
        )
        then, self._after_setup = self._after_setup, None
        if then is not None:
            made.add_done_callback(lambda _done: self.w._post(lambda: self.model() is not None and then()))
