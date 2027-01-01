"""What goes with a prompt besides its words: files, each as its path, and pictures. Also as the manager's window hands
them to a project, in JSON: a picture that is a file goes as its path, which the project reads."""

from __future__ import annotations

import base64
import pathlib
from collections.abc import Iterable
from dataclasses import dataclass

from candide.agents.events import PromptImage, WentWith
from candide.core.files import read_regular

PICTURES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
MOST_PICTURE_BYTES = 20_000_000


@dataclass(frozen=True)
class Attached:
    """As its window shows it."""

    name: str
    image: PromptImage | None = None  # sent as a picture
    path: pathlib.Path | None = None  # else sent as this path

    @property
    def told(self) -> WentWith:
        return WentWith(self.name, str(self.path) if self.path is not None else "")


def images_of(attached: Iterable[Attached]) -> list[PromptImage]:
    return [each.image for each in attached if each.image is not None]


def paths_of(attached: Iterable[Attached]) -> list[tuple[pathlib.Path, str]]:
    """As the prompt's files are given to the session: with no selection."""
    return [(each.path, "") for each in attached if each.image is None and each.path is not None]


def handed(attached: Iterable[Attached]) -> list[dict]:
    """For `taken_in`, in another process."""
    return [_handed(each) for each in attached]


def _handed(attached: Attached) -> dict:
    said = {"name": attached.name}
    if attached.path is not None:
        said["path"] = str(attached.path)
    if attached.path is not None and (mime := PICTURES.get(attached.path.suffix.lower())):
        said["picture"] = mime
    elif attached.image is not None:
        said |= {"picture": attached.image.mime, "data": base64.b64encode(attached.image.data).decode()}
    return said


def taken_in(said: Iterable[dict], takes_images: bool | None = None) -> list[Attached]:
    """`takes_images`: False for an agent that has none, to which a picture's path goes."""
    return [_taken_in(each, takes_images is not False) for each in said]


def _taken_in(said: dict, as_picture: bool) -> Attached:
    path, mime = pathlib.Path(said["path"]) if said.get("path") else None, said.get("picture")
    if mime and path is None:
        return Attached(said["name"], PromptImage(mime, base64.b64decode(said["data"])))
    if mime and as_picture:
        try:
            return Attached(said["name"], PromptImage(mime, read_regular(path, MOST_PICTURE_BYTES, allow_symlink=True)), path)
        except OSError:  # gone or too large meanwhile: the agent says so when it reads it
            pass
    return Attached(said["name"], path=path)
