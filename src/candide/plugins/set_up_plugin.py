"""What Meson and CMake have beside a plain build: folders that are set up with options, emptied, installed from, deleted."""

from __future__ import annotations

import pathlib
import re
import tempfile
import threading

from candide.core.build_sources import TOP, named_in, source_of, sources_of
from candide.core.files import project_text, when_not_read
from candide.core.memory_checks import folder_of, sanitizer
from candide.plugins.build_model import BuildModel, option_text
from candide.plugins.build_plugin import BuildPlugin
from candide.plugins.clang_tidy_check import ClangTidyCheck
from candide.plugins.configure_messages import SOURCE as CONFIGURE_SOURCE, configure_errors, configure_warnings
from candide.plugins.meson_jobs import Finished, RunResult
from candide.plugins.setup_choices import SetupChoices, asks_for
from candide.plugins.stack_depth import StackDepth
from candide.plugins.target_links import Links, links_of
from candide.plugins.zephyr_messages import has_read_options

_MADE = re.compile(r"^(?:Created |CPack: - package: )(.+?)(?: generated\.)?$")


class SetUpPlugin(ClangTidyCheck, StackDepth, BuildPlugin):
    def __init__(self, core, system):
        self._questioned = threading.Lock()  # a build folder is: a tool that is asked about one makes it again when it is deleted meanwhile
        super().__init__(core, system)
        self._register({
            "setup_choices": (self.setup_choices, False),
            "library_asked": (self.library_asked, False),
            "links": (self.links, False),
            "compare_folders": (self.compare_folders, False),
            "configure_all": (self.configure_all, True),
            "clean": (self.clean, True),
            "install": (self.install, True),
            "installed_parts": (self.installed_parts, False),
            "package": (self.package, True),
            "find_errors": (self.find_errors, True),
            "check": (self.check, True),
            "stack": (self.stack, True),
            "delete_folder": (self.delete_folder, True),
        })

    def sources(self) -> tuple[str, ...]:
        """The folders of the project that can be set up: its top, or several below."""
        return sources_of(self._core.workspace.root, self._core.workspace.files(), self.file)

    def _configured_again(self, folder: pathlib.Path, finished: Finished) -> None:
        self._say_configured(folder, finished, source_of(self._core.workspace, self._core.workspace.active_build) or TOP)

    def _say_configured(self, folder: pathlib.Path, finished: Finished, source: str) -> None:
        """What is wrong in the build files, until a command that needs them works."""
        root = self._core.workspace.root
        found = configure_errors(finished.lines, root, folder, root / source) if finished.exit_code else []
        found = found or configure_warnings(finished.lines, root, root / source)
        if not found and not has_read_options(finished.lines):
            found = [fact for fact in self._core.facts.all("diagnostic") if fact.source == CONFIGURE_SOURCE and fact.data["severity"] == "warning"]
        if found or finished.exit_code == 0:
            self._replace_facts(CONFIGURE_SOURCE, found)

    def _clean_argv(self, folder: pathlib.Path) -> list[str]:
        raise NotImplementedError

    def _install_argv(self, folder: pathlib.Path, part: str) -> list[str]:
        """Of what is built already; `part` "" for all of it."""
        raise NotImplementedError

    def _package_argv(self, folder: pathlib.Path) -> list[str]:
        raise NotImplementedError

    def setup_choices(self, source: str = "") -> SetupChoices:
        """What the project offers whoever sets up a build folder: its options with their defaults, its files that
        describe a compiler or a machine, its presets."""
        raise NotImplementedError

    def library_asked(self, name: str) -> tuple[str, int] | None:
        """Where the build files look for a library: a path and a line, 0-based."""
        return asks_for(name, self._core.workspace.files(), self._own_text)

    def links(self, target: str) -> Links:
        """What a target of the active folder uses (the libraries it is linked with, what is generated for it) and what uses it."""
        model = self.model()
        if model is None:
            raise ValueError("no build folder is set up")
        return links_of(model.targets, target, self._uses(model))

    def _uses(self, model: BuildModel) -> dict[str, set[str]]:
        """By the ids of the targets."""
        return {target.id: set(target.uses) for target in model.targets}

    def compare_folders(self, name: str, other: str = "") -> list[tuple[str, str, str]]:
        """The options that build folder `name` and `other` (without it, the active one) do not have alike: each with its value
        in both, "" where it is not there."""
        ours, theirs = (self._option_values(each) for each in (name, other or self._active_name()))
        return [(option, ours.get(option, ""), theirs.get(option, "")) for option in {**ours, **theirs} if ours.get(option) != theirs.get(option)]

    def _active_name(self) -> str:
        active = self._core.workspace.active_build
        if active is None:
            raise ValueError("no build folder is set up")
        return active.name

    def _option_values(self, name: str) -> dict[str, str]:
        folder = next((each.path for each in self._build.folders() if each.name == name), None)
        if folder is None:
            raise ValueError(f"no {self.title} build folder named {name!r}")
        shown = (option for option in self._read_model(folder).options if option.section != "advanced")
        return {option.name: option_text(option).replace(str(folder), "(the build folder)") for option in shown}

    def configure_all(self, values: dict[str, str]) -> RunResult:
        """Set several options of the active folder at once: {name: value}."""
        raise NotImplementedError

    def _own_text(self, path: str) -> str | None:
        return project_text(self._core.workspace.root, {}, path)

    def clean(self) -> RunResult:
        """Delete what the active folder has built, not how it is set up."""
        return self._on_active(self._clean_argv, True)

    def _parts_installed(self, folder: pathlib.Path) -> set[str]:
        raise NotImplementedError

    def installed_parts(self) -> list[str]:
        """What can be installed without the rest: CMake calls it a component ("Unspecified" when it has no name), Meson a tag
        (runtime, devel, man...)."""
        folder = self._core.workspace.active_build
        return [] if folder is None else sorted(self._parts_installed(folder.path))

    def install(self, into: str = "", part: str = "") -> RunResult:
        """Build the active folder, then install it: programs, libraries, headers. `into`, a folder relative to the project, gets
        them as if it were the root of the disk; else they go where the prefix says (/usr/local). `part`: only that
        one of installed_parts."""
        if part and part not in self.installed_parts():
            raise ValueError(f"the build installs no {part!r}: it has {', '.join(self.installed_parts()) or 'only the whole'}")
        env = {"DESTDIR": str(self._inside(into))} if into else None
        built = self._compile([])
        if built.cancelled or built.exit_code != 0:
            return built
        return self._on_active(lambda folder: self._install_argv(folder, part), True, env=env)

    def package(self) -> RunResult:
        """Make the archive one gives away: Meson's has the sources of the last commit, CMake's what the project installs."""
        return self._on_active(self._package_argv, True, lambda _folder, finished: with_what_it_made(finished))

    def _checking_options(self, kind: str) -> list[str]:
        """What a folder set up as the active one, but for a check of memory_checks, is given."""
        raise NotImplementedError

    def find_errors(self, kind: str = "memory") -> RunResult:
        """Run the tests built with the compiler's checks, in a build folder of their own, build-<kind>, which becomes the active
        one: `kind` is "memory" (memory used wrongly, leaks, undefined behaviour) or "threads" (data races). What they find is in
        Problems, at the project's line, with where the memory was freed and allocated. Set up as the active folder is."""
        sanitizer(kind)  # refuses the others
        active = self._core.workspace.active_build
        source = "" if active is None else self._build.made_from(active.path) or ""
        name = named_in(source or TOP, folder_of(kind))
        if name in (folder.name for folder in self._build.folders()):
            self.select(name)
        elif (made := self.setup(name, "debug", options=self._checking_options(kind), source=source)).exit_code != 0:
            return made
        self._core.wait_until_posted()
        return self._test([])

    def delete_folder(self, name: str) -> str:
        """Delete build folder `name` with all that was built in it. The next of the project becomes the active one."""
        folder = next((each for each in self._build.folders() if each.name == name), None)
        if folder is None:
            raise ValueError(f"no {self.title} build folder named {name!r}")
        active = self._core.workspace.active_build
        if active is not None and active.name == name:
            self._jobs.cancel_all()
        there = self._inside(name)
        # Aside first: ctest, a language server or a build that stops may still write in it, by its name.
        with tempfile.TemporaryDirectory(prefix=f"{there.name}.deleted-", dir=there.parent, ignore_cleanup_errors=True) as aside, self._questioned:
            when_not_read(lambda: there.rename(pathlib.Path(aside) / there.name))  # simplify: on Windows a file in it that stays open refuses it
        if self._activate(None if active is None or active.name == name else active.name) is None:
            self._core.post(lambda: self._core.workspace.set_active_build(None))
        return name

    def _inside(self, name: str) -> pathlib.Path:
        root = self._core.workspace.root.resolve()
        path = root / name
        if path == root or path.resolve() != path or not path.is_relative_to(root):
            raise ValueError(f"{name!r} is not a folder of the project's own")
        return path


def with_what_it_made(finished: Finished) -> RunResult:
    files = [pathlib.PurePath(found.group(1)).name for line in finished.lines if (found := _MADE.match(line.strip()))]
    return RunResult("", finished.exit_code, finished.cancelled, finished.seconds, note=", ".join(files))
