"""The peaks not yet in the facts, in a small file beside them: they outlive a Candide that is killed."""

from __future__ import annotations

import datetime
import json
import logging
import pathlib
from collections.abc import Mapping
from dataclasses import asdict

import pydantic

from candide.core.files import read_json, write_atomic
from candide.core.usage import Peak

_LOGGER = logging.getLogger(__name__)
_MAX_BYTES = 1024 * 1024
_PEAKS = pydantic.TypeAdapter(dict[str, Peak])


class PeaksAside:
    def __init__(self, folder: pathlib.Path | None):
        self._file = folder / "peaks.json" if folder is not None else None

    def write(self, peaks: Mapping[str, Peak]) -> None:
        if self._file is None:
            return
        try:
            write_atomic(self._file, json.dumps({name: asdict(peak) for name, peak in peaks.items()}))
        except OSError as error:
            _LOGGER.warning("the peaks are not kept aside: %s", error)

    def take(self) -> tuple[dict[str, Peak], datetime.datetime] | None:
        """What a Candide that did not end left, and when it was last there."""
        if self._file is None:
            return None
        try:
            peaks = _PEAKS.validate_python(read_json(self._file, _MAX_BYTES, allow_symlink=False) or {})
            return (peaks, datetime.datetime.fromtimestamp(max(peak.last for peak in peaks.values()))) if peaks else None
        except (ValueError, OverflowError, OSError) as error:
            _LOGGER.warning("ignoring %s: %s", self._file, error)
            return None

    def forget(self) -> None:
        if self._file is None:
            return
        try:
            self._file.unlink(missing_ok=True)
        except OSError as error:
            _LOGGER.warning("cannot remove %s: %s", self._file, error)
