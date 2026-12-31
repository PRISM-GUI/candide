"""What goes with the agent's prompt: pictures pasted or dropped, and files. Each shows above the prompt with a cross
that takes it out. A picture goes as a picture; any other file as its path, which the agent reads, so that neither a
large file nor one that is not text weighs on the prompt."""

from __future__ import annotations

import pathlib
import threading
import time
from collections.abc import Callable

import prism

from candide.agents.conversation import Attached
from candide.agents.events import PromptImage
from candide.core.files import read_regular

PICTURES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
MOST_PICTURE_BYTES = 20_000_000
_TAKE_OUT = "unattach:"
_SAME_DROP_SECONDS = 2.0  # the prompt, then the window, hear of one drop at once
# simplify: a pool of chips made at start, as PRISM's `each` places its parts one above another even in a flow; past
# them, how many more. A flow of `each` (asked of PRISM) makes one chip an attachment, with no pool.
CHIPS = 24
CHIPPED = hasattr(prism, "chip")  # simplify: with PRISM 0.1.19 and before, a line of names and crosses; drop it then
FLOW_HEIGHT = 100  # three lines of chips; past them, the flow scrolls


def images_of(attached: list[Attached]) -> list[PromptImage]:
    return [each.image for each in attached if each.image is not None]


def paths_of(attached: list[Attached]) -> list[tuple[pathlib.Path, str]]:
    """As the prompt's files are given to the session: with no selection."""
    return [(each.path, "") for each in attached if each.image is None and each.path is not None]


def chips_line(attached: list[Attached]) -> tuple[str, list[tuple]]:
    """One row: each name, then a cross that is a link taking it out."""
    text, spans = "", []
    for index, each in enumerate(attached):
        text += f"{each.name} "
        begin = len(text.encode())
        text += "✕"
        spans.append((begin, len(text.encode()), "link", f"{_TAKE_OUT}{index}"))
        text += "    "
    return text, spans


def place_chips(vb, chips: list[tuple], more) -> None:
    """Side by side, onto the next line when one does not fit, and scrolled past three lines."""
    if not hasattr(vb, "flow"):
        # simplify: a PRISM with chips but no flow puts them on one line, which a few fill.
        vb.hstack(lambda: (*(vb.visible_if(show, lambda chip=chip: vb.widget(chip)) for chip, show in chips), vb.widget(more), vb.spacer()))
        return
    vb.flow(lambda: [*(vb.widget(chip, visible=show) for chip, show in chips), vb.widget(more)], max_height=FLOW_HEIGHT)


def _size(path: pathlib.Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _new_chip(window, index: int) -> tuple:
    chip = window.new_field(prism.chip("", tooltip="Goes with your next message: its x takes it out"), f"ag_chip_{index}")
    return chip, window.new_field(prism.field(False), f"ag_chip_show_{index}")


class Attachments:
    """Held by the Agents panel. `refusal()` says why the agent takes no picture, "" when it may. The window's thread,
    but for the reading of a picture."""

    def __init__(self, window, refusal: Callable[[], str]):
        self.w = window
        self._refusal = refusal
        self._attached: list[Attached] = []
        self._reading: set[pathlib.Path] = set()
        self._dropped: tuple[list[str], float] = ([], 0.0)  # on the prompt, and when
        window.ag_prompt.on_paste_image(self.add_image)
        window.ag_attached.set_link_click(self._clicked)
        self._chips = [_new_chip(window, index) for index in range(CHIPS)] if CHIPPED else []
        self._on_chips: list[Attached | None] = [None] * len(self._chips)  # what each shows, its thumbnail set
        for index, (chip, _show) in enumerate(self._chips):
            chip.on_close(lambda _closes, index=index: self._take_out(index))

    def shown(self) -> str:
        """What the user reads above the prompt."""
        if not self._chips:
            return self.w.ag_attached.text
        names = [chip.text for chip, show in self._chips if show.value]
        return "  ".join([*names, *([self.w.ag_chips_more.value] if self.w.ag_chips_more.value else [])])

    @property
    def chips(self) -> list:
        """The chips and the fields that show them, with a PRISM that has chips."""
        return list(self._chips)

    @property
    def attached(self) -> list[Attached]:
        return list(self._attached)

    @property
    def reading(self) -> bool:
        """A picture is still being read: a message sent now would go without it."""
        return bool(self._reading)

    def dropped_on_prompt(self, paths: list[str]) -> None:
        self._dropped = (list(paths), time.monotonic())
        self.add_files([pathlib.Path(path) for path in paths])

    def took_drop(self, paths: list[str]) -> bool:
        """Whether the prompt took this drop already: the window hears of every drop after the widget under it."""
        (taken, when), self._dropped = self._dropped, ([], 0.0)
        return taken == list(paths) and time.monotonic() - when < _SAME_DROP_SECONDS

    def add_image(self, mime: str, data: bytes, name: str = "") -> None:
        if refusal := self._refusal():
            self.w.status.value = refusal
            return
        number = 1 + sum(each.image is not None for each in self._attached)
        self._add(Attached(name or f"Picture {number}", PromptImage(mime, data)))

    def add_files(self, paths: list[pathlib.Path]) -> None:
        for path in paths:
            if path.is_dir():
                self.w.status.value = f"{path.name} is a folder: only files go with a prompt"
            elif PICTURES.get(path.suffix.lower()) and not self._refusal():
                self._read_picture(path)
            elif all(each.path != path for each in self._attached):
                if PICTURES.get(path.suffix.lower()):
                    self.w.status.value = f"{self._refusal()}: the path of {path.name} goes"
                self._add(Attached(path.name, path=path))

    def _read_picture(self, path: pathlib.Path) -> None:
        """Aside: the disk may be slow. One too large goes as its path."""
        if path in self._reading or any(each.path == path for each in self._attached):
            return
        self._reading.add(path)

        def read() -> None:
            try:
                data = read_regular(path, MOST_PICTURE_BYTES, allow_symlink=True)
            except OSError as error:
                large = _size(path) > MOST_PICTURE_BYTES  # the agent reads it itself
                self.w._post(lambda error=error: self._not_read(path, error, large))
                return
            self.w._post(lambda: self._read(path, data))

        threading.Thread(target=read, name="candide-attach", daemon=True).start()

    def _read(self, path: pathlib.Path, data: bytes) -> None:
        self._reading.discard(path)
        self._add(Attached(path.name, PromptImage(PICTURES[path.suffix.lower()], data), path))

    def _not_read(self, path: pathlib.Path, error: OSError, large: bool) -> None:
        self._reading.discard(path)
        if large:
            self.w.status.value = f"{path.name} is too large to go as a picture: its path goes"
            self._add(Attached(path.name, path=path))
        else:
            self.w.status.value = f"{path.name}: {error.strerror or error}"

    def _add(self, attached: Attached) -> None:
        self._attached.append(attached)
        self._show()

    def _clicked(self, target: str) -> None:
        index = target.removeprefix(_TAKE_OUT)
        if target.startswith(_TAKE_OUT) and index.isdecimal():
            self._take_out(int(index))

    def _take_out(self, index: int) -> None:
        if index < len(self._attached):
            del self._attached[index]
            self._show()

    def take(self) -> list[Attached]:
        """All of them, leaving none; `restore` puts them back."""
        taken, self._attached = self._attached, []
        self._show()
        return taken

    def restore(self, attached: list[Attached]) -> None:
        self._attached = list(attached)
        self._show()

    def _show(self) -> None:
        self.w.ag_attached_show.value = bool(self._attached)
        if self._chips:
            self._show_chips()
            return
        self.w.ag_attached.clear()
        if self._attached:
            self.w.ag_attached.append([chips_line(self._attached)])

    def _show_chips(self) -> None:
        for index, (chip, show) in enumerate(self._chips):
            each = self._attached[index] if index < len(self._attached) else None
            show.value = each is not None
            if each is None or each is self._on_chips[index]:
                continue
            self._on_chips[index] = each
            chip.text = each.name
            try:
                chip.set_thumbnail(each.image.data if each.image is not None else None)
            except ValueError:  # a picture PRISM cannot draw: its name says it
                chip.set_thumbnail(None)
        more = len(self._attached) - len(self._chips)
        self.w.ag_chips_more.value = f"+{more} more" if more > 0 else ""
