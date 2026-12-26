"""`stack` of the build systems of C and C++: how deep a program's stack goes, as its compiler says."""

from __future__ import annotations

import json
import pathlib
import sys
import tempfile
from dataclasses import replace

from candide.core import machine, stack_use
from candide.core.compile_flags import entry_words, is_msvc, split_command, without_outputs
from candide.core.stack_use import Frame
from candide.core.trust import Trust
from candide.plugins.binary_sizes import nm_lines
from candide.plugins.build_plugin import result_of
from candide.plugins.clang_tidy_check import NO_COMMANDS
from candide.plugins.compile_commands import read_all_entries
from candide.plugins.meson_jobs import RunResult

_ALONE = "the compiler does not say what calls what: each function is counted alone"
_CHAINS = "the deepest calls from each function that nothing calls by its name, as main, an interrupt or a task. +: at least, for it calls what is not known (a library, a pointer) or itself"


class StackDepth:
    """Beside BuildPlugin, whose core and jobs it uses."""

    def stack(self, target: str) -> RunResult:
        """Build a program in C or C++, then compile the project's files again, aside, for the compiler to say how much stack each function takes and
        what it calls. run.hottest then says how deep each goes, and the user's Profile tab shows it. For the size of a task's stack."""
        if not Trust().trusts(self._core.workspace.root):
            raise ValueError("This compiles the project: trust this folder first")
        built = self._core.programs.built(target)
        if isinstance(built, str):
            raise ValueError(built)
        entries = self._stack_entries()
        title = f"The stack of {target}"
        with tempfile.TemporaryDirectory(prefix="candide-stack-") as place:
            folder = pathlib.Path(place)
            (folder / stack_use.COMMANDS).write_text(json.dumps(entries), encoding="utf-8")
            at_once = min(self._most_at_once or machine.processors(), len(entries))
            argv = [sys.executable, "-P", "-m", "candide.core.stack_use", place, str(at_once)]
            finished = self._jobs.run(self._core.workspace.active_build.name, argv, self._core.workspace.root, cancellable=True, title=title)
            if finished.cancelled:
                return result_of(finished, command=title)
            frames, has_calls = self._frames(folder, entries)
        if not frames:
            return result_of(replace(finished, exit_code=finished.exit_code or 1), command=title, note="The compiler does not say what its functions take")
        profile = stack_use.stack_profile(title, stack_use.of_program(frames, self._symbols(built.executable)), _CHAINS if has_calls else _ALONE)
        self._core.profiler.show(profile)
        return result_of(finished, command=title, note=f"{profile.total:.0f} bytes at the deepest")

    def _stack_entries(self) -> list[dict]:
        # simplify: all that is compiled, for the other programs too. Upgrade: what the linker was given for this one.
        try:
            listed = read_all_entries(self._core)
        except ValueError:
            listed = {}
        entries = []
        for path, entry in listed.items():
            compiler, flags = split_command(entry_words(entry))
            if path.suffix in stack_use.SOURCES and compiler and not is_msvc(compiler):
                entries.append({"directory": entry["directory"], "file": entry["file"], "arguments": [compiler, *without_outputs(flags)]})
        if not entries:
            raise ValueError(NO_COMMANDS)
        return entries

    def _frames(self, folder: pathlib.Path, entries: list[dict]) -> tuple[dict[str, Frame], bool]:
        """And whether the compiler said the calls."""
        read, has_calls = [], False
        for number, entry in enumerate(entries):
            for reader, suffix in ((stack_use.read_calls, ".ci"), (stack_use.read_frames, ".su")):
                file = folder / f"{number}{suffix}"
                if file.is_file():
                    read.append(reader(file.read_text(encoding="utf-8", errors="replace"), number, entry["directory"]))
                    has_calls |= suffix == ".ci"
                    break
        frames = stack_use.merged(read)
        return frames if has_calls else self._as_written(frames), has_calls

    def _as_written(self, frames: dict[str, Frame]) -> dict[str, Frame]:
        """clang says the linker's names."""
        assembler = self._core.assembler
        if assembler is None or not frames:
            return frames
        names = assembler.demangled("\n".join(frame.symbol for frame in frames.values())).splitlines()
        return {key: replace(frame, name=name) for (key, frame), name in zip(frames.items(), names)} if len(names) == len(frames) else frames

    def _symbols(self, program: pathlib.Path) -> set[str]:
        try:
            lines = nm_lines(self._core.runner, self._core.workspace.root, program, demangled=False)
        except RuntimeError:
            return set()
        return {line.rsplit(" ", 1)[-1] for line in lines}
