"""Trying the commits of a history with the test of a Cargo or a Go project: the command that Candide runs for that one test,
in the copy of the repository instead of the user's folder."""

from __future__ import annotations

import pathlib
import re
import shutil
from collections.abc import Callable, Sequence

from candide.core.ansi import strip_ansi
from candide.plugins import cargo_tests, go_tests
from candide.plugins.breaking_build import BUILD, LONGEST_BUILD

Run = Callable[[list[str], pathlib.Path, dict[str, str], float], tuple[int, list[str]]]

_ERROR = re.compile(r"error(\[\w+\])?:")
_MOST_WORD = 300  # letters of what the tool said, in a sentence


class ToolchainTrier:
    """What trying a commit of a project that a tool knows all of has: that test alone, run as the project's own plugin runs it."""

    def __init__(self, core, system: str, name: str, run: Run):
        self._name, self._run = name, run
        self._env = core.build_environments[system]()  # it refuses what the user's own builds refuse
        self._target = core.commands.run(f"{system}.test_command", name=name)
        self.source = _inside(core.workspace.root, self._target.folder)  # where that command runs, in the copy

    def refusal(self, _copy: pathlib.Path) -> str:
        """Why no commit can be tried, "" when they all can."""
        return ""

    def try_commit(self, _commit, folder: pathlib.Path, where: pathlib.Path) -> tuple[bool | None, list[str]]:
        """Whether the test passes in `where`, the copy of the project, and what it printed."""
        if not where.is_dir():
            return None, []  # a commit that has no project there tells nothing
        code, lines = self._run(list(self._target.command), where, self._environment(folder, where), LONGEST_BUILD)
        said = [strip_ansi(line) for line in lines]
        return self.answer(code, said), said

    def answer(self, exit_code: int, lines: Sequence[str]) -> bool | None:
        """True when the test passed, False when it failed, None when what it said does not tell."""
        raise NotImplementedError

    def why(self, lines: Sequence[str]) -> str:
        """Why the last commit could not run the test, in one sentence."""
        raise NotImplementedError

    def _environment(self, folder: pathlib.Path, where: pathlib.Path) -> dict[str, str]:
        return {**self._env, **dict(self._target.environment)}


class CargoTrier(ToolchainTrier):
    """`cargo test` for that test alone, in the copy. The commits build in one folder of the search, so what did not change
    between them is not compiled again."""

    def __init__(self, core, system: str, name: str, run: Run):
        super().__init__(core, system, name, run)
        self._root = core.workspace.root

    def try_commit(self, commit, folder: pathlib.Path, where: pathlib.Path) -> tuple[bool | None, list[str]]:
        if where.is_dir():
            lend_lock(self._root / self.source, where)
        return super().try_commit(commit, folder, where)

    def answer(self, exit_code: int, lines: Sequence[str]) -> bool | None:
        return cargo_tests.answer_of(self._name, exit_code, lines)

    def why(self, lines: Sequence[str]) -> str:
        """The first error: what cargo could not read, or the code of the mistake."""
        return next((line.strip() for line in lines if _ERROR.match(line)), "")[:_MOST_WORD]

    def _environment(self, folder: pathlib.Path, where: pathlib.Path) -> dict[str, str]:
        # An old Cargo.toml or rust-toolchain.toml may name another toolchain, which is not downloaded here.
        return {**super()._environment(folder, where), "CARGO_TARGET_DIR": str(folder / BUILD), "RUSTUP_AUTO_INSTALL": "0"}


class GoTrier(ToolchainTrier):
    """`go test` for that test alone, in the copy; go keeps what it compiled in its own cache, as it does for the user."""

    def answer(self, _exit_code: int, lines: Sequence[str]) -> bool | None:
        return go_tests.answer_of(self._name, lines)

    def _environment(self, folder: pathlib.Path, where: pathlib.Path) -> dict[str, str]:
        return {**super()._environment(folder, where), "GOWORK": work_file(folder, where)}

    def why(self, lines: Sequence[str]) -> str:
        """What go could not compile: the line under the one that names the package and its files."""
        said = list(map(str.strip, lines))
        at = next((at for at, line in enumerate(said) if line.startswith("#")), None)
        below = said[at + 1] if at is not None and at + 1 < len(said) else ""
        return (below or _first_with(said, "error"))[:_MOST_WORD]


def lend_lock(crate: pathlib.Path, where: pathlib.Path) -> None:
    """The versions the user's own builds use, for a project whose Cargo.lock is not committed: the newest ones that cargo
    would choose instead may break the test at every commit."""
    lock, copied = crate / "Cargo.lock", where / "Cargo.lock"
    if lock.is_file() and not copied.exists():
        shutil.copyfile(lock, copied)


def work_file(folder: pathlib.Path, where: pathlib.Path) -> str:
    """The go.work that `where` belongs to in `folder`, or none: one the user named, or that is above the copy, would lead
    to the folders of today."""
    within = (each for each in (where, *where.parents) if each.is_relative_to(folder))
    return next((str(each / "go.work") for each in within if (each / "go.work").is_file()), "off")


def _first_with(lines: Sequence[str], word: str) -> str:
    """The first of `lines` that says `word`, without its blanks, cut to 300 letters; "" when none does."""
    return next((line.strip() for line in lines if word in line), "")[:_MOST_WORD]


def _inside(root: pathlib.Path, folder: str) -> str:
    """`folder` as a path from `root`, where the copy of the project is; "" for that folder itself."""
    path = pathlib.Path(folder)
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else ""
