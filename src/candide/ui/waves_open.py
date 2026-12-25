"""What the Waves tab can show: the simulations there are and the files opened; and the reading of one, or of two side by side."""

from __future__ import annotations

import dataclasses
import pathlib
from collections.abc import Callable, Iterable

from candide.core.vcd import Waves, WavesError
from candide.core.wave_files import read_waves
from candide.core.waves_compare import Compared, compared


@dataclasses.dataclass(frozen=True)
class File:
    """Waves another program made; read by the names of a simulation of Candide's (plugins/fpga.py: Simulated)."""

    title: str  # its path in the project
    waves: pathlib.Path
    number: int  # below 0
    ok: bool = True
    failed_at: None = None
    note: str = ""

    @property
    def bench(self) -> str:
        return self.title


class OpenWaves:
    """By their titles, the simulations first."""

    def __init__(self, root: pathlib.Path, simulations: Callable[[], Iterable]):
        self._root, self._simulations = root, simulations
        self._files: dict[str, File] = {}
        self._reads = 0

    def all(self) -> dict[str, object]:
        return {run.title: run for run in self._simulations()} | self._files

    def is_file(self, title: str) -> bool:
        return title in self._files

    def open(self, path: str) -> None:
        """Again too, when it changed."""
        self._reads += 1
        self._files[path] = File(path, self._root / path, -self._reads)

    def close(self, path: str) -> None:
        self._files.pop(path, None)

    def changed(self, paths: set[str]) -> set[str]:
        """The files among them that are open: they will be read again."""
        found = paths & set(self._files)
        for path in found:
            self.open(path)
        return found


def read_beside(shown, other, known: Waves | None, root: pathlib.Path) -> tuple[Waves, Compared | None, str]:
    """Any thread. `known`: the waves of `shown`, when they were read; `other`: None for nothing beside them. The text says why
    the other ones are not there."""
    waves = known or read_waves(shown.waves, root)
    if other is None:
        return waves, None, ""
    try:
        return waves, compared(waves, read_waves(other.waves, root)), ""
    except WavesError as error:
        return waves, None, f"{other.title}: {error}"
