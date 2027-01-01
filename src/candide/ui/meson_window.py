"""The Meson, CMake or Cargo panel: which build folder is used and how it is set up, what it builds, its options, what it needs."""

from __future__ import annotations

import fnmatch
import functools
import logging
import pathlib
from collections.abc import Callable

from candide.core import build_limit
from candide.core.build_system import NOTHING_TO_BUILD, SET_UP, TOOLCHAINS, build_command, build_system, title_of
from candide.core.settings import SettingsError
from candide.core.trust import Trust
from candide.plugins.meson import meson_program
from candide.plugins.build_model import Library, Option, option_text, shown_path
from candide.ui.offers import Offer
from candide.ui import targets_tree
from candide.ui.build_setup import SetupForm
from candide.ui.clipboard import copy_text
from candide.ui.meson_panel import dependency_rows, folder_summary, library_rows, profile_said

_LOGGER = logging.getLogger(__name__)
_PACKAGES = "node.packages"  # the offer to install them
_SCRIPTS = "node.scripts"  # that to let some of them run what they bring
_NAMED = 4  # packages in one line
_BUILD = "build.setup"  # the offer to set the build up
_NOT_SET_UP = "The build is not set up yet: until it is, C and C++ files may show errors that are not real."
_OUTDATED = "build.outdated"
_MEMORY = "build.memory"
_BUILD_FILES = {
    "meson": ("meson.build", "meson_options.txt", "meson.options", "*.wrap"),
    "cmake": ("CMakeLists.txt", "*.cmake"),
    "make": ("[Mm]akefile*", "GNUmakefile", "*.mk", "*.mak", "configure*"),
}
_WITHOUT_OPTIONS = ("go", "node", "make")
_WITH_FOLDERS = (*SET_UP, "cargo", "go")  # "folders" of Cargo are its profiles, of Go its modules
_UNREAD = ": its options and targets show after a build from Candide"  # one made outside it was not asked for them
_PRESET_KINDS = (
    ("configure", "Set up", "cmake.setup_preset"),
    ("build", "Build", "cmake.build_preset"),
    ("test", "Test", "cmake.test_preset"),
    ("package", "Package", "cmake.package_preset"),
    ("workflow", "All the steps of", "cmake.workflow_preset"),
)
_ALL_PARTS, _NAMELESS = "All of it", "what has no component"  # CMake: Unspecified
_NEW_FOLDER = "New Build Folder\u2026"
_SETS_UP = [
    _NEW_FOLDER, "-", "Check the Code", "-", "Reconfigure", "Clean", "Wipe and Rebuild", "-", "Install\u2026", "Make a Package", "-", "Delete a Build Folder\u2026", "-", "Cancel",
]
_MORE = {
    "meson": _SETS_UP, "cmake": [_NEW_FOLDER, "Preset\u2026", *_SETS_UP[1:]],
    "cargo": ["Check the Code", "Wipe and Rebuild", "-", "Cancel"], "go": ["Check the Code", "-", "Cancel"],
    "make": ["Check the Code", "Wipe and Rebuild", "-", "Cancel"],
}
_ASIDE = "installed"  # the folder of the build folder that an installation to look at goes to


def more_items(system: str | None) -> list[str]:
    """What the panel's menu has: the lines of the Build menu that are about the folder."""
    return _MORE.get(system or "", ["Cancel"])


def _outdated_text(changed: list[str], system: str | None) -> str:
    others = f" and {len(changed) - 1} more" if len(changed) > 1 else ""
    if system == "make":
        return f"{changed[0]}{others} changed: the targets, and the flags of C and C++ files, are those of before until make is asked again."
    return f"{changed[0]}{others} changed after the build was set up: until it is again, C and C++ files may show old errors."


class MesonSide:
    """Held by the window, `w`: its meson_* and setup_* fields."""

    def __init__(self, window):
        self.w = window
        self._menu_target: targets_tree.Target | None = None  # the one the menu was opened on
        self._libraries: tuple[Library, ...] = ()
        self._folder = ""  # the one the panel shows as used
        self._listed: str | None = None  # what the list of folders told last
        self._left_old: frozenset[str] = frozenset()  # changed build files the user does not want to take in yet
        self.form = SetupForm(window, self)
        window.meson_options_source.changed = self._options_changed
        window.meson_options.observe_selection(self._option_selected)
        window.meson_targets.observe_activate(window.meson_targets_source.activate)
        window.meson_targets_source.choose, window.meson_targets_source.open = self._target_chosen, self._open_source
        window.meson_where.observe(self._folder_chosen)
        window.meson_build.observe(lambda _clicks: window._build_chosen("Build"))
        window.meson_more.on_choice(window._build_chosen)
        window.meson_apply.observe(lambda _clicks: self._apply())
        window.meson_undo.observe(lambda _clicks: self._forget())
        window.meson_libraries.observe_activate(window.meson_libraries_source.activate)
        window.cmake_dependencies.observe_activate(window.cmake_dependencies_source.activate)
        window.meson_targets_menu.on_open(self._targets_menu_items)
        window.meson_targets_menu.on_choice(self._targets_menu_choice)
        window.meson_setup.observe(lambda _clicks: self.show_setup())
        window.meson_trust.observe(lambda _clicks: window._git.ask_trust())

    def build_panel(self, vb):
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(lambda: (
                    vb.visible_if(w.meson_has_folders, lambda: vb.widget(w.meson_where)),
                    vb.spacer(),
                    vb.widget(w.meson_build),
                    vb.widget(w.meson_more),
                )),
                vb.widget(w.meson_folder),
                vb.visible_if(w.meson_missing, lambda: vb.hstack(lambda: (vb.widget(w.meson_setup), vb.spacer()))),
                vb.visible_if(w.meson_untrusted, lambda: vb.hstack(lambda: (vb.widget(w.meson_trust), vb.spacer()))),
                vb.tabs(
                    w.meson_tabs,
                    [
                        ("Scripts" if self.system == "node" else "Targets", self._build_targets),
                        *([("Options", self._build_options)] if self.system not in _WITHOUT_OPTIONS else []),
                        *([("Libraries", self._build_libraries), ("Wraps", w._wraps.build_tab)] if self.system == "meson" else []),
                        *([("Dependencies", self._build_dependencies)] if self.system == "cmake" else []),
                    ],
                ),
            )
        )

    def _build_targets(self, vb) -> None:
        vb.vstack(
            lambda: (
                vb.tree(self.w.meson_targets, detail=False, filter=True),
                vb.when_empty("Nothing to build is known yet"),
                vb.context_menu(self.w.meson_targets_menu),
            )
        )

    def _build_options(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.table(w.meson_options, filter=True, stretch=0),
                vb.visible_if(w.meson_option_show, lambda: vb.widget(w.meson_option)),
                vb.visible_if(w.meson_has_changes, lambda: vb.hstack(lambda: (
                    vb.widget(w.meson_changes), vb.spacer(), vb.widget(w.meson_undo), vb.widget(w.meson_apply),
                ))),
            )
        )

    def _build_libraries(self, vb) -> None:
        vb.vstack(
            lambda: (
                vb.tree(self.w.meson_libraries, detail=False, filter=True),
                vb.when_empty("The build looked for no library"),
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
        libraries = library_rows(self._libraries)
        self.w.cmake_dependencies_source.show_noted(
            [*dependency_rows(found), *libraries],
            [*(functools.partial(self.w._go_to_line, each.path, each.line) for each in found), *self._to_libraries()],
        )
        self.w.cmake_dependencies_none.value = "The project downloads nothing (FetchContent, CPM), and the build looked for no library"
        self.w.cmake_dependencies.refresh()

    def _to_libraries(self) -> list[Callable[[], None]]:
        return [functools.partial(self._show_library, each.name) for each in self._libraries]

    def _show_library(self, name: str) -> None:
        """Where the build asks for it."""
        asked = self.w._runner.submit(self.w.core.commands.run, self.command("library_asked"), name=name)

        def found() -> None:
            place = asked.result() if asked.exception() is None else None
            if place is None:
                self.w.status.value = f"No build file names {name}: another library may need it"
            else:
                self.w._go_to_line(*place)

        asked.add_done_callback(lambda _done: self.w._post(found))

    def refresh(self) -> None:
        model = self.w.core.commands.run(self.command("model")) if self.system else None
        unread = self.system == "cmake" and model is not None and not model.options
        self.w.meson_folder.value = self._summary(model) + (_UNREAD if unread else "")
        self.w.meson_untrusted.value = self.wants_trust
        self.w.meson_missing.value = model is None and self.system is not None
        self.w.meson_options_source.show(model.options if model else ())
        self._options_changed()
        self.w.meson_targets_source.show(model, self.w.core.workspace.root)
        self._libraries = model.libraries if model else ()
        libraries = library_rows(self._libraries)
        self.w.meson_libraries_source.show_noted(libraries, self._to_libraries())
        self._read_folders()
        if self.system == "node":
            self._offer_packages()
        if self.system in SET_UP:
            self._offer_setup()
        if self.system in _BUILD_FILES:
            self._offer_reconfigure()
        for handle in (self.w.meson_options, self.w.meson_targets, self.w.meson_libraries):
            handle.refresh()
        self.w._wraps.refresh()
        if self.system == "cmake":
            self._read_dependencies()
        if self.w._tests is not None:
            self.w._tests.build_changed(model)
        if self.w._python is not None:
            self.w._python.check_build()

    def system_changed(self) -> None:
        """Another build system builds the project, or one does at last."""
        self.w.meson_more.items = more_items(self.system)
        self.w._offers.withdraw(_BUILD)
        self.refresh()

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
            _OUTDATED, _outdated_text(changed, self.system), "Ask make" if self.system == "make" else "Configure again",
            lambda: self.w._run_command(self.command("reconfigure"), worker=self.w.core.builder),
            "Not now", kept=False, refuse=lambda: setattr(self, "_left_old", frozenset(changed)), first=True,
        ))

    def lacked_memory(self, again: Callable[[], object]) -> None:
        """After a build that ran out of memory; `again` starts it once more."""
        settings = self.w.core.settings
        if (fewer := build_limit.fewer(settings.current.build_jobs)) is None:
            return

        def build() -> None:
            try:
                settings.set_here("build_jobs", fewer)
            except (OSError, SettingsError) as error:
                self.w.status.value = f"Not built again: {error}"
                return
            again()

        text = "The memory ran out while compiling: fewer files at once need less. Settings keeps it so for this project."
        button = f"Build again, {build_limit.files_at_once(fewer)} at once"
        self.w._offers.make(Offer(_MEMORY, text, button, build, "Not now", kept=False, first=True))

    def _offer_packages(self) -> None:
        if not (command := self.w.core.commands.run("node.lacks")):
            self.w._offers.withdraw(_PACKAGES)
            return
        text = f"The packages that package.json asks for are not installed: {command}"
        self.w._offers.make(Offer(_PACKAGES, text, "Install them", self._install_packages, first=True))

    def _install_packages(self) -> None:
        """The package manager may come with them: what the project still lacks is looked at again."""
        done = self.w._run_command("node.install", worker=self.w.core.builder)
        done.add_done_callback(lambda _done: self.w._post(self._packages_installed))

    def _packages_installed(self) -> None:
        self.w._setup.look()
        self._offer_scripts()

    def _offer_scripts(self) -> None:
        if not (names := self.w.core.commands.run("node.held_back")):
            self.w._offers.withdraw(_SCRIPTS)
            return
        fit = len(names) <= _NAMED
        text = f"pnpm did not run the install scripts of {', '.join(names) if fit else f'{len(names)} packages'}, which may not work without them. Allowed, they are in pnpm-workspace.yaml."
        act = functools.partial(self._allow_scripts, names) if fit else functools.partial(self._choose_scripts, names)
        self.w._offers.make(Offer(_SCRIPTS, text, "Allow them" if fit else "Choose\u2026", act, "Not now", kept=False))

    def _choose_scripts(self, names: list[str]) -> None:
        """Too many for one line: all are read before any is allowed. What is not chosen is offered again."""
        rows = [(name, functools.partial(self._allow_scripts, [name])) for name in names]
        self.w._quick.choose([*rows, (f"All {len(names)} of them", functools.partial(self._allow_scripts, names))], "Which package may run its install script?")

    def _allow_scripts(self, names: list[str]) -> None:
        done = self.w._run_command("node.allow_scripts", worker=self.w.core.builder, packages=names)
        done.add_done_callback(lambda _done: self.w._post(self._offer_scripts))

    def _summary(self, model) -> str:
        if self.system not in TOOLCHAINS or model is None:
            return folder_summary(model)
        if self.wants_trust:
            return f"{title_of(self.system)} runs programs that the project brings."
        if self.system == "go" and len(self.call("folders") or []) > 1:
            return f"The programs of the module {self.w.core.workspace.active_build.name}"
        return {"cargo": f"Builds {profile_said(model.folder.name)}", "go": "The project's programs", "node": "The scripts of package.json", "make": "The programs and the commands of the Makefile"}[self.system]

    @property
    def wants_trust(self) -> bool:
        """A toolchain's: it runs nothing in a folder the user does not trust."""
        return self.system in TOOLCHAINS and not Trust().trusts(self.w.core.workspace.root)

    def _option_selected(self, rows: list[int]) -> None:
        about = self.w.meson_options_source.about(rows[0]) if rows else ""
        self.w.meson_option.value, self.w.meson_option_show.value = about, bool(about)

    def _options_changed(self) -> None:
        many = len(self.w.meson_options_source.pending)
        self.w.meson_changes.value = f"{many} option{'s' if many > 1 else ''} to change"
        self.w.meson_has_changes.value = many > 0

    def _apply(self) -> None:
        """All at once: Meson and CMake take a while for each time they run."""
        values = dict(self.w.meson_options_source.pending)
        self.w._run_command(self.command("configure_all"), worker=self.w.core.builder, values=values)

    def _forget(self) -> None:
        self.w.meson_options_source.forget()
        self.w.meson_options.refresh()
        self._options_changed()

    def _read_folders(self) -> None:
        """On a worker: each is looked into. With them, what the project's options are worth of themselves."""
        if self.system not in _WITH_FOLDERS or self.wants_trust:
            return
        folders = self.w._runner.submit(self.w.core.commands.run, self.command("folders"))
        folders.add_done_callback(lambda done: self.w._post(lambda: self._show_folders(done)))
        if self.system in SET_UP:
            choices = self.w._runner.submit(self._defaults)
            choices.add_done_callback(lambda done: self.w._post(lambda: self._show_defaults(done)))

    def _defaults(self) -> tuple[Option, ...]:
        name = self.command("setup_choices")
        there = name in {info.name for info in self.w.core.commands.list()}
        return self.w.core.commands.run(name).options if there else ()

    def _show_defaults(self, done) -> None:
        if done.cancelled() or done.exception() is not None:
            return
        self.w.meson_options_source.know_defaults(done.result())
        self.w.meson_options.refresh()

    def _show_folders(self, done) -> None:
        if done.cancelled() or done.exception() is not None:
            _LOGGER.warning("cannot list the build folders")
            return
        active = self.w.core.workspace.active_build
        names = done.result()
        self._folder = active.name if active is not None else ""
        self.w.meson_where.options = [*names, *([_NEW_FOLDER] if self.system in SET_UP else [])]
        self.w.meson_where.value = self._folder if self._folder in names else None
        self.w.meson_has_folders.value = len(names) > (0 if self.system in SET_UP else 1)

    def _folder_chosen(self, name) -> None:
        """The list also tells what it had when it is filled again: that is nobody's choice."""
        before, self._listed = self._listed, name
        if name in (None, before, self._folder):
            return
        if name == _NEW_FOLDER:
            self.w.meson_where.value = self._folder or None
            self.show_setup()
        else:
            self._folder = name
            self.w._run_command(self.command("select"), name=name)

    def install(self) -> None:
        """Asks where first: the usual place is the whole computer's."""
        model = self.model()
        prefix = next((option_text(option) for option in model.options if option.name in ("prefix", "CMAKE_INSTALL_PREFIX")), "its prefix")
        aside = f"{self.w.core.workspace.active_build.name}/{_ASIDE}"
        where = {f"Into {aside}, to look at what it installs": aside, f"Into {prefix}": ""}

        def go(into: str, part: str) -> None:
            self.w._run_command(self.command("install"), worker=self.w.core.builder, into=into, part=part)

        def chosen(row: str) -> None:
            parts = self.call("installed_parts") or []
            if len(parts) < 2:
                return go(where[row], "")
            what = {_ALL_PARTS: "", **{f"Only {_NAMELESS if part == 'Unspecified' else part}": part for part in parts}}
            self.w._choose(list(what), lambda said: go(where[row], what[said]), "Install what?")

        self.w._choose(list(where), chosen, "Build, then install where?")

    def compare_folders(self) -> None:
        """The options that two folders do not have alike, as a diff: from the chosen one to the one in use."""
        w, folders, folder = self.w, self.call("folders") or [], self.w.core.workspace.active_build
        active = folder.name if folder else ""

        def compare(name: str) -> None:
            asked = w._runner.submit(w.core.commands.run, self.command("compare_folders"), name=name)
            asked.add_done_callback(lambda done: w._post(lambda: self._show_compared(name, active, done)))

        w._choose([name for name in folders if name != active], compare, f"Compare {active} with which build folder?", "The project has no other build folder")

    def _show_compared(self, name: str, active: str, done) -> None:
        if done.exception() is not None:
            self.w.status.value = f"Not compared: {done.exception()}"
        elif rows := done.result():
            self.w._git.show_text_diff(f"{name} \u2192 {active}", _as_diff(name, active, rows))
            self.w.status.value = f"\u2212 {name}, + {active}"
        else:
            self.w.status.value = f"{name} and {active} are set up alike"

    def open_terminal(self) -> None:
        """A shell that finds what the active folder built, its libraries and Python modules too: `meson devenv`."""
        w, folder = self.w, self.w.core.workspace.active_build
        if not Trust().trusts(w.core.workspace.root):
            w._git.ask_trust()  # Meson runs what the folder holds
        elif self.has_folder(self.open_terminal) and folder is not None:
            w._terminals.open_shell_by(folder.name, [*meson_program(), "devenv", "-C", str(folder.path), "-w", str(w.core.workspace.root)])

    def delete_folder(self) -> None:
        def ask(name: str) -> None:
            question = f"Delete {name} and all that was built in it? The project's files stay."
            self.w._git.ask(question, "Delete", lambda: self.w._run_command(self.command("delete_folder"), worker=self.w.core.builder, name=name))

        self.w._choose(self.call("folders") or [], ask, "Delete which build folder?", "The project has no build folder")

    def _target_chosen(self, label: str, target) -> None:
        w = self.w
        if label == targets_tree.BUILD:
            w._run_command(self.command("build_target"), worker=w.core.builder, target=target.name)
        elif label == targets_tree.RUN:
            w._run_command("run.target", worker=w.core.builder, target=target.name)
        elif label == targets_tree.DEBUG:
            w._debug.debug_program("", target.name)
        elif label == targets_tree.COPY:
            copy_text(target.name)
        elif label == targets_tree.SHOW:
            self._open_source(target.declared, target.line)
        elif label == targets_tree.LINKS:
            asked = w._runner.submit(w.core.commands.run, self.command("links"), target=target.name)
            asked.add_done_callback(lambda done: w._post(lambda: self._show_links(target.name, done)))

    def _show_links(self, name: str, done) -> None:
        """One target a row; the chosen one goes to its build file."""
        if done.exception() is not None:
            self.w.status.value = f"What {name} uses is not known: {done.exception()}"
            return
        links = done.result()
        rows = {f"{said} {other}": other for said, others in (("uses", links.uses), ("used by", links.used_by)) for other in others}

        def go(row: str) -> None:
            model = self.call("model")
            there = next((each for each in (model.targets if model else ()) if each.name == rows[row]), None)
            if there is not None and there.declared:
                self._open_source(there.declared, there.line)

        self.w._choose(list(rows), go, f"What {name} uses, and what uses it", f"{name} uses no target, and none uses it")

    def _open_source(self, path: str, line: int | None = None) -> None:
        shown = shown_path(pathlib.Path(path), self.w.core.workspace.root)
        if line is None:
            self.w._open(shown)
        else:
            self.w._go_to_line(shown, line)

    def _targets_menu_items(self) -> list[str] | None:
        source, node = self.w.meson_targets_source, self.w.meson_targets.selected
        self._menu_target = source.target(node)  # the list may change while the menu is open
        items = source.menu(node)
        return items if items is None or self.system in SET_UP else [item for item in items if item != targets_tree.LINKS]

    def _targets_menu_choice(self, label: str) -> None:
        if self._menu_target is not None:
            self._target_chosen(label, self._menu_target)

    @property
    def system(self) -> str | None:
        """One of the build systems, or None."""
        return build_system(self.w.core)

    def command(self, action: str) -> str:
        """The name of the project's own `build`, `test`..."""
        return build_command(self.w.core, action)

    def call(self, action: str):
        """What the build system answers, or None when the project has none."""
        if self.system is None:
            self.w.status.value = NOTHING_TO_BUILD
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

        self.w._choose(list(rows), chosen, "Which preset?")

    def model(self):
        return self.call("model")

    def has_folder(self, then: Callable[[], object]) -> bool:
        """False, with the form that makes one, when there is nowhere to build yet; once it is made, `then` goes on
        with what was asked."""
        if self.wants_trust:
            self.w._git.ask_trust()
            return False
        if self.system not in SET_UP or self.model() is not None:
            return True
        if self.w.core.firmware is not None and self.w.core.firmware.chooses_board():
            self.w._board.choose_board(then)
            self.w.status.value = "Nothing is built yet: first choose the board"
            return False
        self.show_setup(then)
        self.w.status.value = "Nothing is built yet: first choose how"
        return False

    def show_setup(self, then: Callable[[], object] | None = None) -> None:
        self.form.show(then)


def _as_diff(old: str, new: str, rows: list[tuple[str, str, str]]) -> str:
    """Each option's two values one under the other."""
    count = len(rows)
    lines = (f"-{option} = {before}\n+{option} = {after}\n" for option, before, after in rows)
    return f"--- a/{old}\n+++ b/{new}\n@@ -1,{count} +1,{count} @@\n{''.join(lines)}"
