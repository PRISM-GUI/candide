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


def any_refused(root: pathlib.Path) -> bool:
    return bool(_all().get(str(root.resolve())))


def refuse(root: pathlib.Path, offer: str) -> None:
    said, key = _all(), str(root.resolve())
    _write({**said, key: sorted({*said.get(key, []), offer})})


def forget(root: pathlib.Path) -> None:
    """Everything said no to in this project may be offered again."""
    _write({key: offers for key, offers in _all().items() if key != str(root.resolve())})


def _write(said: dict[str, list[str]]) -> None:
    _file().parent.mkdir(parents=True, exist_ok=True)
    write_atomic(_file(), json.dumps(said, indent=1))
