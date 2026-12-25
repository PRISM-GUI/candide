"""The models and efforts each agent offered last, to choose from before it runs: only a running one tells."""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

import pydantic

from candide.agents.events import Option
from candide.agents.preferences import KEPT
from candide.core.files import read_json, write_atomic

_LOGGER = logging.getLogger(__name__)
_MAX_BYTES = 1024 * 1024
_FILE = pydantic.TypeAdapter(dict[str, tuple[Option, ...]])


class KnownOptions:
    """Read once: for a file that one process has."""

    def __init__(self, file: Path):
        self._file = file
        self._known = self._read()

    def of(self, agent: str) -> tuple[Option, ...]:
        return self._known.get(agent, ())

    def heard(self, agent: str, options: tuple[Option, ...]) -> None:
        offered = tuple(option for option in options if option.category in KEPT and option.values)
        if offered and offered != self.of(agent):
            self._known = {**self._known, agent: offered}
            self._write()

    def choose(self, agent: str, id: str, value: str | bool) -> str:
        """Another value of one it offered: the option's category."""
        category = next(option.category for option in self.of(agent) if option.id == id)
        self.heard(agent, tuple(replace(option, value=value) if option.id == id else option for option in self.of(agent)))
        return category

    def _write(self) -> None:
        try:
            write_atomic(self._file, _FILE.dump_json(self._known).decode())
        except OSError as error:
            _LOGGER.warning("the agent's models are not remembered: %s", error)

    def _read(self) -> dict[str, tuple[Option, ...]]:
        try:
            return _FILE.validate_python(read_json(self._file, _MAX_BYTES) or {})
        except pydantic.ValidationError:
            return {}
