"""The clones on other machines the user named for each project (`box:~/prog/project`), newest first, to choose from
again. In the user's own files: a project cannot add one."""

from __future__ import annotations

import json
from pathlib import Path

import pydantic

from candide.core.files import read_json, write_atomic
from candide.core.trust import user_state

_KEPT = 8
_MAX_BYTES = 256 * 1024
_FILE = pydantic.TypeAdapter(dict[str, list[str]])


class KnownPlaces:
    def __init__(self, file: Path | None = None):
        self._file = file or user_state() / "agent-places.json"

    def of(self, project: Path) -> list[str]:
        return self._read().get(str(project.resolve()), [])

    def used(self, project: Path, place: str) -> None:
        others = [each for each in self.of(project) if each != place]
        every = {**self._read(), str(project.resolve()): [place, *others][:_KEPT]}
        self._file.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(self._file, json.dumps(every, indent=1))

    def _read(self) -> dict[str, list[str]]:
        try:
            return _FILE.validate_python(read_json(self._file, _MAX_BYTES) or {})
        except pydantic.ValidationError:
            return {}
