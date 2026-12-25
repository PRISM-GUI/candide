"""The model and effort last picked for each agent: a new session starts with them. Nothing else
is kept: a mode that allows everything must be chosen each time."""

from __future__ import annotations

import logging
from pathlib import Path

import pydantic

from candide.core.files import read_json, write_atomic

_LOGGER = logging.getLogger(__name__)
KEPT = ("model", "thought_level")  # option categories, in the order to set them: a model has its efforts
_MAX_BYTES = 100_000
_FILE = pydantic.TypeAdapter(dict[str, dict[str, str | bool]])


class Preferences:
    """Read again at each use: another window may have changed them."""

    def __init__(self, file: Path, before: Preferences | None = None):
        """`before`: what holds for an agent until something is picked here."""
        self._file, self._before = file, before

    def of(self, agent: str) -> dict[str, str | bool]:
        earlier = self._before.of(agent) if self._before is not None else {}
        return {**earlier, **self._read().get(agent, {})}

    def picked(self, agent: str, category: str, value: str | bool) -> None:
        if category not in KEPT:
            return
        every = self._read()
        every[agent] = {**every.get(agent, {}), category: value}
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(self._file, _FILE.dump_json(every, indent=1).decode())
        except OSError as error:
            _LOGGER.warning("the agent's model is not remembered: %s", error)

    def _read(self) -> dict[str, dict[str, str | bool]]:
        try:
            return _FILE.validate_python(read_json(self._file, _MAX_BYTES) or {})
        except pydantic.ValidationError:
            return {}
