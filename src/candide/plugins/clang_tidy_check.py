"""`check` of the build systems of C and C++: clang-tidy, by the compile commands that the build says."""

from __future__ import annotations

import json
import pathlib
import sys
import tempfile
from dataclasses import replace

from candide.core import clang_tidy, machine
from candide.core.trust import Trust
from candide.core.workspace import is_library, is_vendored
from candide.plugins.build_plugin import CHECK_SOURCE, result_of
from candide.plugins.compile_commands import nearest_compiled, read_entries, users_of
from candide.plugins.compiler_output import diagnostics, shown
from candide.plugins.meson_jobs import Finished, RunResult

NO_COMMANDS = "There is no list of what this project compiles yet: build it first"
_COMPILED = (".c", ".cc", ".cpp", ".cxx", ".c++", ".m", ".mm")
_MOST_NAMED = 3


class ClangTidyCheck:
    """Beside BuildPlugin, whose core and jobs it uses."""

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
