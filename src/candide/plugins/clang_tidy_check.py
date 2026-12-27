"""`check` of the build systems of C and C++: clang-tidy, by the compile commands that the build says."""

from __future__ import annotations

import json
import pathlib
import re
import sys
import tempfile
from collections.abc import Collection
from dataclasses import replace

from candide.core import clang_tidy, machine, tidy_fixes
from candide.core.facts import Fact
from candide.core.files import is_own_file, save_text
from candide.core.location import utf16_to_byte
from candide.core.trust import Trust
from candide.core.workspace import is_library, is_vendored
from candide.plugins.build_plugin import CHECK_SOURCE, result_of
from candide.plugins.compile_commands import nearest_compiled, read_entries, users_of
from candide.plugins.compiler_output import diagnostics, shown
from candide.plugins.meson_jobs import Finished, RunResult

NO_COMMANDS = "There is no list of what this project compiles yet: build it first"
_COMPILED = (".c", ".cc", ".cpp", ".cxx", ".c++", ".m", ".mm")
_MOST_NAMED = 3
_BRACKET = re.compile(r"\s\[([^\]]*)\]$")
_NOT_A_CHECK = "-warnings-as-errors"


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
            fixes = [] if finished.cancelled else _fixes_kept(place, root)
        return self._what_was_found(finished, set() if finished.cancelled else set(chosen) if files else None, title, fixes)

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

    def _what_was_found(self, finished: Finished, among: set[str] | None, title: str, fixes: list[tidy_fixes.Fix]) -> RunResult:
        """`among`: the files that were read, whose old problems go; None for all of them."""
        root = self._core.workspace.root
        unread = {line.partition(":")[0] for line in finished.lines if clang_tidy.not_read(line)}
        said = diagnostics([line for line in finished.lines if not clang_tidy.not_read(line)], root, root)
        found = clang_tidy.once(replace(fact, source=CHECK_SOURCE) for fact in said if not is_library(root, fact.location.path) and not is_vendored(fact.location.path))
        found = _with_fixes(found, fixes, root)
        kept = [fact for fact in self._core.facts.all("diagnostic") if fact.source == CHECK_SOURCE and fact.location.path not in among] if among is not None else []
        self._replace_facts(CHECK_SOURCE, clang_tidy.once([*kept, *found]))
        note = f"clang cannot read all of {len(unread)} file{"" if len(unread) == 1 else "s"}, which {'is' if len(unread) == 1 else 'are'} for another compiler" if unread else ""
        return result_of(finished, command=title, errors=sum(fact.data["severity"] == "error" for fact in found), warnings=sum(fact.data["severity"] == "warning" for fact in found), note=note)


def may_be_fixed(root: pathlib.Path, path: str) -> bool:
    """Whether a fix may change `path`: the project's own code, not somebody else's, kept in it or outside."""
    return not is_library(root, path) and not is_vendored(path) and is_own_file(root, path)


def _fixes_kept(folder: str, root: pathlib.Path) -> list[tidy_fixes.Fix]:
    """Those clang-tidy would make, the files named from the project's root and only its own; [] when it wrote none."""
    try:
        said = json.loads((pathlib.Path(folder) / clang_tidy.FIXES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    fixes = [fix for data in said if (fix := tidy_fixes.fix_of(data)) is not None] if isinstance(said, list) else []
    return [_from_root(fix, root) for fix in fixes if may_be_fixed(root, fix.path) and all(may_be_fixed(root, hunk.path) for hunk in fix.hunks)]


def _from_root(fix: tidy_fixes.Fix, root: pathlib.Path) -> tidy_fixes.Fix:
    """The paths as the window and the facts name them: from the project's root."""

    def there(path: str) -> str:
        return shown(pathlib.PurePath(path), root)

    hunks = tuple(hunk._replace(path=there(hunk.path)) for hunk in fix.hunks)
    return fix._replace(path=there(fix.path), hunks=hunks)


def _with_fixes(found: list[Fact], fixes: list[tidy_fixes.Fix], root: pathlib.Path) -> list[Fact]:
    """Each problem with the change clang-tidy would make for it, under "fix"."""
    if not fixes:
        return found
    by_place: dict[tuple[str, int, str], list[tidy_fixes.Fix]] = {}
    for fix in fixes:
        by_place.setdefault((fix.path, fix.line, fix.check), []).append(fix)
    with_fix = []
    for fact in found:
        fix = _fix_at(fact, by_place, root)
        with_fix.append(fact if fix is None else replace(fact, data={**(fact.data or {}), "fix": fix}))
    return with_fix


def _fix_at(fact: Fact, by_place: dict[tuple[str, int, str], list[tidy_fixes.Fix]], root: pathlib.Path) -> tidy_fixes.Fix | None:
    """The one for this problem: the bracket may name several checks, and the column may count letters or UTF-16 units."""
    line, path = fact.location.range.start.line, fact.location.path
    candidates = [fix for check in _checks_of(fact) for fix in by_place.get((path, line, check), ())]
    said = (fact.data or {}).get("column")
    exact = [fix for fix in candidates if fix.column == said]
    return exact[0] if exact else next((fix for fix in candidates if fix.column in _columns_of(fact, root)), None)


def _checks_of(fact: Fact) -> list[str]:
    """Those the bracket at the end of its message names, without -warnings-as-errors."""
    said = _BRACKET.search(fact.message)
    return [name for name in map(str.strip, said[1].split(",")) if name and name != _NOT_A_CHECK] if said else []


def _columns_of(fact: Fact, root: pathlib.Path) -> set[int]:
    """Where its column is, in bytes: the editor counts UTF-16 units, and a compiler may count cells of the screen."""
    at = fact.location.range.start
    try:
        lines = (root / fact.location.path).read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        return set()
    return {utf16_to_byte(lines[at.line], at.character)} if at.line < len(lines) else set()


def fix_check(core, path: str, line: int, check: str = "", all_like_it: bool = False) -> str:
    """Make the change clang-tidy itself proposes for the problem at the 1-based `line` of `path`, or for every problem of
    `check` in the project, and write the files. Refused when one of them has edits the user did not save."""
    if all_like_it and not check:
        raise ValueError("say which check to fix: its name is the bracket at the end of the problem")
    found = with_a_fix(core)
    chosen = _of_check(found, check) if all_like_it else _at_line(found, path, line, check)
    if not chosen:
        raise ValueError("clang-tidy proposes no fix there: check the code first")
    fixed = tidy_fixes.made([fix for _fact, fix in chosen], lambda path: text_now(core, path))
    if unsaved := [name for name, text in fixed.texts.items() if text_now(core, name) != _on_disk(core, name)]:
        return f"refused: unsaved edits in {', '.join(unsaved)}"
    unwritten = [name for name, text in fixed.texts.items() if not _written(core, name, text)]
    return told(core, chosen, fixed, unwritten)


def _written(core, name: str, text: str) -> bool:
    try:
        save_text(core.workspace.root / name, text)
    except OSError:
        return False
    if core.local_history is not None:
        core.local_history.saved(name)
    return True


def told(core, chosen: list[tuple[Fact, tidy_fixes.Fix]], fixed: tidy_fixes.Made, unwritten: Collection[str] = ()) -> str:
    """The problems that were fixed go, and those below them follow their lines. Answers what was done, in words."""
    done = [chosen[index] for index in fixed.done]
    gone = [fact for fact, fix in done if not any(hunk.path in unwritten for hunk in fix.hunks)]
    files = [path for path in fixed.texts if path not in unwritten]
    for path in dict.fromkeys([*files, *(fact.location.path for fact in gone)]):
        kept = [fact for fact in core.facts.of(path, "diagnostic") if fact.source == CHECK_SOURCE and fact not in gone]
        core.facts.replace(CHECK_SOURCE, path, [_moved(fact, fixed) for fact in kept] if path in files else kept)
    said = f"Fixed {len(gone)} place{'' if len(gone) == 1 else 's'} in {len(files)} file{'' if len(files) == 1 else 's'}" if gone else "Nothing was fixed"
    if fixed.left:
        said += f"; {fixed.left} left, {'its' if fixed.left == 1 else 'their'} lines changed: check again"
    return said + (f"; not written: {', '.join(unwritten)}" if unwritten else "")


def _moved(fact: Fact, fixed: tidy_fixes.Made) -> Fact:
    here = fact.location.range
    start, end = (replace(at, line=fixed.line_now(fact.location.path, at.line)) for at in (here.start, here.end))
    return replace(fact, location=replace(fact.location, range=replace(here, start=start, end=end)))


def with_a_fix(core) -> list[tuple[Fact, tidy_fixes.Fix]]:
    """The problems of the check that carry what clang-tidy would change."""
    said = ((fact, tidy_fixes.fix_of((fact.data or {}).get("fix"))) for fact in core.facts.all("diagnostic") if fact.source == CHECK_SOURCE)
    return [(fact, fix) for fact, fix in said if fix is not None]


def _at_line(found: list[tuple[Fact, tidy_fixes.Fix]], path: str, line: int, check: str) -> list[tuple[Fact, tidy_fixes.Fix]]:
    return [
        (fact, fix) for fact, fix in found
        if fact.location.path == path and fact.location.range.start.line == line - 1 and (not check or fix.check == check)
    ]


def _of_check(found: list[tuple[Fact, tidy_fixes.Fix]], check: str) -> list[tuple[Fact, tidy_fixes.Fix]]:
    return [(fact, fix) for fact, fix in found if fix.check == check]


def text_now(core, path: str) -> str:
    """As the editor has it, or as the disk does; ValueError for a file that is not the project's own."""
    if not may_be_fixed(core.workspace.root, path):
        raise ValueError(f"{path} is not the project's own")
    document = core.documents.get(path)
    return _on_disk(core, path) if document is None else document.text


def _on_disk(core, path: str) -> str:
    return (core.workspace.root / path).read_text(encoding="utf-8")
