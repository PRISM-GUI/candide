"""What Meson and CMake have beside a plain build: folders that are set up with options, emptied, installed from, deleted."""

from __future__ import annotations

import json
import pathlib
import re
import sys
import tempfile
from dataclasses import replace

from candide.core import clang_tidy, machine
from candide.core.files import project_text
from candide.core.memory_checks import sanitizer
from candide.core.trust import Trust
from candide.core.workspace import is_library, is_vendored
from candide.plugins.build_plugin import CHECK_SOURCE, BuildPlugin, result_of
from candide.plugins.compile_commands import nearest_compiled, read_entries, users_of
from candide.plugins.compiler_output import diagnostics, shown
from candide.plugins.meson_jobs import Finished, RunResult
from candide.plugins.setup_choices import SetupChoices, asks_for

NO_COMMANDS = "There is no list of what this project compiles yet: build it first"
_COMPILED = (".c", ".cc", ".cpp", ".cxx", ".c++", ".m", ".mm")
_MOST_NAMED = 3
_MADE = re.compile(r"^(?:Created |CPack: - package: )(.+?)(?: generated\.)?$")


class SetUpPlugin(BuildPlugin):
    def __init__(self, core, system):
        super().__init__(core, system)
        self._register({
            "setup_choices": (self.setup_choices, False),
            "library_asked": (self.library_asked, False),
            "configure_all": (self.configure_all, True),
            "clean": (self.clean, True),
            "install": (self.install, True),
            "package": (self.package, True),
            "find_errors": (self.find_errors, True),
            "check": (self.check, True),
            "delete_folder": (self.delete_folder, True),
        })

    def _clean_argv(self, folder: pathlib.Path) -> list[str]:
        raise NotImplementedError

    def _install_argv(self, folder: pathlib.Path) -> list[str]:
        """Of what is built already."""
        raise NotImplementedError

    def _package_argv(self, folder: pathlib.Path) -> list[str]:
        raise NotImplementedError

    def setup_choices(self) -> SetupChoices:
        """What the project offers whoever sets up a build folder: its options with their defaults, its files that
        describe a compiler or a machine, its presets."""
        raise NotImplementedError

    def library_asked(self, name: str) -> tuple[str, int] | None:
        """Where the build files look for a library: a path and a line, 0-based."""
        return asks_for(name, self._core.workspace.files(), self._own_text)

    def configure_all(self, values: dict[str, str]) -> RunResult:
        """Set several options of the active folder at once: {name: value}."""
        raise NotImplementedError

    def _own_text(self, path: str) -> str | None:
        return project_text(self._core.workspace.root, {}, path)

    def clean(self) -> RunResult:
        """Delete what the active folder has built, not how it is set up."""
        return self._on_active(self._clean_argv, True)

    def install(self, into: str = "") -> RunResult:
        """Build the active folder, then install it: programs, libraries, headers. `into`, a folder relative to the project, gets
        them as if it were the root of the disk; else they go where the prefix says (/usr/local)."""
        env = {"DESTDIR": str(self._inside(into))} if into else None
        built = self._compile([])
        if built.cancelled or built.exit_code != 0:
            return built
        return self._on_active(self._install_argv, True, env=env)

    def package(self) -> RunResult:
        """Make the archive one gives away: Meson's has the sources of the last commit, CMake's what the project installs."""
        return self._on_active(self._package_argv, True, lambda _folder, finished: _with_what_it_made(finished))

    def check(self, files: list[str] | None = None) -> RunResult:
        """Look for likely mistakes and slow code in C and C++ with clang-tidy; what it says shows in Problems, beside what the build says.
        In all the project's files, which takes minutes for hundreds of them, or in `files`. The project's .clang-tidy says what to look for."""
        root = self._core.workspace.root
        if not Trust().trusts(root):
            raise ValueError("clang-tidy reads the project's build: trust this folder first")
        if (tidy := clang_tidy.program(root)) is None:
            raise ValueError(clang_tidy.NONE)
        chosen = self._to_check(files)
        if not chosen:
            raise ValueError("Nothing to check: the build compiles none of these files" if files else NO_COMMANDS)
        entries = read_entries(self._core)
        words = clang_tidy.arguments(tidy, has_settings=(root / clang_tidy.SETTINGS).is_file())
        with tempfile.TemporaryDirectory(prefix="candide-tidy-") as place:
            (pathlib.Path(place) / clang_tidy.COMMANDS).write_text(json.dumps(clang_tidy.commands_of(entries, chosen)), encoding="utf-8")
            at_once = min(self._most_at_once or machine.processors(), len(chosen))
            argv = [sys.executable, "-P", "-m", "candide.core.clang_tidy", place, str(at_once), *words]
            title = f"clang-tidy {', '.join(chosen) if len(chosen) <= _MOST_NAMED else f'{len(chosen)} files'}"
            active = self._core.workspace.active_build
            finished = self._jobs.run(active.name, argv, root, cancellable=True, title=title)
        return self._what_was_found(finished, set() if finished.cancelled else set(chosen) if files else None, title)

    def _to_check(self, files: list[str] | None) -> list[str]:
        """Those the build compiles; for a header, one that includes it."""
        try:
            entries = read_entries(self._core)
        except ValueError:
            return []
        build = self._core.workspace.active_build
        made = shown(build.path, self._core.workspace.root) + "/" if build else ""
        own = {path: entry for path, entry in entries.items() if not is_vendored(path) and not (made and path.startswith(made)) and path.endswith(_COMPILED)}
        if files is None:
            return list(own)
        users = users_of(self._core.module_map.uses()) if self._core.module_map is not None else {}
        return list(dict.fromkeys(source for path in files if (source := nearest_compiled(path, own, users))))

    def _what_was_found(self, finished: Finished, among: set[str] | None, title: str) -> RunResult:
        """`among`: the files that were read, whose old problems go; None for all of them."""
        root = self._core.workspace.root
        unread = {line.partition(":")[0] for line in finished.lines if clang_tidy.not_read(line)}
        said = diagnostics([line for line in finished.lines if not clang_tidy.not_read(line)], root, root)
        found = clang_tidy.once(replace(fact, source=CHECK_SOURCE) for fact in said if not is_library(root, fact.location.path) and not is_vendored(fact.location.path))
        kept = [fact for fact in self._core.facts.all("diagnostic") if fact.source == CHECK_SOURCE and fact.location.path not in among] if among is not None else []
        self._replace_facts(CHECK_SOURCE, clang_tidy.once([*kept, *found]))
        note = f"clang cannot read all of {len(unread)} file{"" if len(unread) == 1 else "s"}, which {'is' if len(unread) == 1 else 'are'} for another compiler" if unread else ""
        return result_of(finished, command=title, errors=sum(fact.data["severity"] == "error" for fact in found), warnings=sum(fact.data["severity"] == "warning" for fact in found), note=note)

    def _checking_options(self, kind: str) -> list[str]:
        """What a folder set up as the active one, but for a check of memory_checks, is given."""
        raise NotImplementedError

    def find_errors(self, kind: str = "memory") -> RunResult:
        """Run the tests built with the compiler's checks, in a build folder of their own, build-<kind>, which becomes the active
        one: `kind` is "memory" (memory used wrongly, leaks, undefined behaviour) or "threads" (data races). What they find is in
        Problems, at the project's line, with where the memory was freed and allocated. Set up as the active folder is."""
        sanitizer(kind)  # refuses the others
        name = f"build-{kind}"
        if name in (folder.name for folder in self._build.folders()):
            self.select(name)
        elif (made := self.setup(name, "debug", options=self._checking_options(kind))).exit_code != 0:
            return made
        self._wait_until_active()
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
        with tempfile.TemporaryDirectory(prefix=f"{there.name}.deleted-", dir=there.parent, ignore_cleanup_errors=True) as aside:
            there.rename(pathlib.Path(aside) / there.name)
        if self._activate(None if active is None or active.name == name else active.name) is None:
            self._core.post(lambda: self._core.workspace.set_active_build(None))
        return name

    def _inside(self, name: str) -> pathlib.Path:
        root = self._core.workspace.root.resolve()
        path = root / name
        if path == root or path.resolve() != path or not path.is_relative_to(root):
            raise ValueError(f"{name!r} is not a folder of the project's own")
        return path


def _with_what_it_made(finished: Finished) -> RunResult:
    files = [pathlib.PurePath(found.group(1)).name for line in finished.lines if (found := _MADE.match(line.strip()))]
    return RunResult("", finished.exit_code, finished.cancelled, finished.seconds, note=", ".join(files))
