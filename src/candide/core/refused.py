"""The offers the user said no to, by project: they are not made again. Kept in the user's state, not in the folder."""

from __future__ import annotations

import json
import pathlib

from candide.core.files import read_json, write_atomic
from candide.core.trust import user_state

_MOST_BYTES = 1_000_000


def _file() -> pathlib.Path:
    return user_state() / "refused.json"


def _all() -> dict[str, list[str]]:
    said = read_json(_file(), _MOST_BYTES)
    return {root: offers for root, offers in said.items() if isinstance(offers, list)} if isinstance(said, dict) else {}


def is_refused(root: pathlib.Path, offer: str) -> bool:
    return offer in _all().get(str(root.resolve()), [])


def refuse(root: pathlib.Path, offer: str) -> None:
    said, key = _all(), str(root.resolve())
    said[key] = sorted({*said.get(key, []), offer})
    _file().parent.mkdir(parents=True, exist_ok=True)
    write_atomic(_file(), json.dumps(said, indent=1))
