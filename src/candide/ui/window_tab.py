"""The window of a program made with PRISM, as a tab beside its code, drawn again after each save. The program runs
elsewhere (plugins/window_pictures.py); this shows the picture it wrote, and goes from a widget in it to its code."""

from __future__ import annotations

import pathlib
from concurrent.futures import Future

from candide.core import page_pictures
from candide.core.code_names import SOURCES, Place, place_of
from candide.core.files import project_text, read_regular
from candide.core.location import Location, Position, Range
from candide.core.run_options import name_of_target, of_target
from candide.core.trust import Trust
from candide.core.uses_prism import imports_prism, uses_prism
from candide.core.workspace import is_vendored

WINDOW_KEY = "window:"  # its tab among the files; no file in the workspace is named so
COMMAND = "run.window_picture"
_MOST_BYTES = 64 << 20
SIZES = {"Its own size": (0, 0), "400 x 700": (400, 700), "800 x 600": (800, 600), "1280 x 800": (1280, 800), "1920 x 1080": (1920, 1080)}
THEMES = {"Its own theme": "", "Light": "light", "Dark": "dark"}
_NO_TARGETS = "The build makes no program"


class WindowSide:
    """Held by the window, `w`: its wn_* fields. UI thread, but where it is said."""

    def __init__(self, window):
        self.w = window
        self._program = ""  # a file's path or a target, as run_options names it
        self._drawing = False
        self._again = False  # something was saved since the drawing one waits for began
        self._project_uses = False
        self._widgets: list[dict] = []  # of the picture shown: what the code calls each, and where it is
        window.wn_picture.observe_spot_click(self._clicked)
        window.wn_tree.observe_activate(self._row_clicked)
        window.wn_tree.observe_selection(lambda _nodes: self._outline())
        window.wn_again.observe(lambda _clicks: self._draw())
        for chosen in (window.wn_size, window.wn_theme):
            chosen.observe(lambda _value: self._draw() if self._program else None)

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(
                    lambda: (
                        vb.widget(w.wn_title), vb.spacer(), vb.widget(w.wn_size), vb.widget(w.wn_theme),
                        vb.widget(w.wn_parts), vb.widget(w.wn_each_save), vb.widget(w.wn_again),
                    )
                ),
                vb.visible_if(w.wn_has_said, lambda: vb.widget(w.wn_said)),
                vb.visible_if(w.wn_there, lambda: self._build_window(vb)),
            )
        )

    def _build_window(self, vb) -> None:
        """The widgets at the left when they are asked for: one hidden under others, or too small, cannot be clicked."""
        w = self.w
        vb.split([(w.wn_parts, lambda: vb.tree(w.wn_tree, detail=False, filter=True)), lambda: vb.canvas(w.wn_picture)], sizes=[200, 800])

    @property
    def there(self) -> bool:
        """Whether there is such a program to draw: the project's, or the Python file that is shown."""
        return self._project_uses or self._shown_script() is not None

    def files_changed(self) -> None:
        self._project_uses = uses_prism(self.w.core.workspace.root, self.w.core.workspace.files())

    def choose(self) -> None:
        """The Python file that is shown, else a program of the build."""
        w = self.w
        if (script := self._shown_script()) is not None:
            self.show(script)
        elif w._meson.system is None:
            w.status.value = "Open the Python file that starts the window first"
        elif w._meson.has_folder(self.choose):
            w._choose(w._executables(), lambda name: self.show(of_target(name)), "Show the window of which program?", _NO_TARGETS)

    def show(self, program: str) -> None:
        if program != self._program:
            self._program, self.w.wn_there.value = program, False
        is_new = not self._is_open()
        self.w._open_tool_tab(WINDOW_KEY)
        if is_new:
            self.w._move_tab(WINDOW_KEY)  # beside the code
        self._draw()

    def saved(self, path: str) -> None:
        """By the user: what an agent writes is not run without asking."""
        language = self.w.core.languages.for_path(path)
        if language is None or language.name == "markdown" or not self.w.wn_each_save.value:
            return
        if self._program and self._is_open() and Trust().trusts(self.w.core.workspace.root):
            self._draw()

    def _is_open(self) -> bool:
        return WINDOW_KEY in self.w.open_files.to_list()

    def _shown_script(self) -> str | None:
        w = self.w
        document = w._documents.get(w._path) if w._path else None
        if document is None or w._path in w._library or not w._path.endswith(".py"):
            return None
        return w._path if imports_prism(document.text) else None

    def _draw(self) -> None:
        if self._drawing:
            self._again = True
            return
        self._drawing, self._again, program = True, False, self._program
        w, name = self.w, name_of_target(program) or program
        w.wn_title.value = f"{_short(name)}: drawing\u2026"
        width, height = SIZES[w.wn_size.value]
        done = w._run_command(COMMAND, worker=w.core.builder, program=program, width=width, height=height, theme=THEMES[w.wn_theme.value])
        done.add_done_callback(lambda done: self._arrived(program, done))

    def _arrived(self, program: str, done: Future) -> None:  # the thread the program was run from
        widgets = []
        try:
            made = done.result()
            image = _read(made["picture"]) if made["picture"] else None
            said, widgets = made["said"], made["widgets"]
        except Exception as error:
            image, said = None, str(error)
        self.w._post(lambda: self._show(program, image, widgets, said))

    def _show(self, program: str, image: page_pictures.PageImage | None, widgets: list[dict], said: str) -> None:
        w, self._drawing = self.w, False
        if program == self._program:
            name = name_of_target(program) or program
            w.wn_said.value, w.wn_has_said.value = said, bool(said)
            if image is not None:
                w.wn_picture.set_image(image.data)
                self._widgets = widgets
                w.wn_picture.set_spots([(each["x"], each["y"], each["width"], each["height"], each["code"]) for each in widgets])
                self._show_widgets()
                w.wn_there.value = True
            old = ", as it was before" if image is None and w.wn_there.value else ""
            w.wn_title.value = _short(name) + old
            w.status.value = f"The window of {name}" if image is not None else f"No picture of the window of {name}"
        if self._again and self._is_open():
            self._draw()

    def _show_widgets(self) -> None:
        """The tree of the widgets of this drawing; those the user closed stay closed while it is drawn again."""
        w = self.w
        opened = w.wn_source.show(self._program, self._widgets)
        w.wn_tree.refresh()
        w.wn_tree.expand_all(opened)
        self._outline()

    def _outline(self) -> None:
        """The widget of the selected row, in the picture."""
        chosen = self.w.wn_tree.selected
        self.w.wn_picture.show_spot(None if chosen is None else self.w.wn_source.index(chosen))

    def _row_clicked(self, node: int) -> None:
        index = self.w.wn_source.index(node)
        if index is not None:
            self._clicked(index)

    def _clicked(self, index: int) -> None:
        if index >= len(self._widgets):
            return
        name = self._widgets[index]["code"]
        self.w._runner.submit(self._look_for, name)

    def _look_for(self, name: str) -> None:  # another thread: it reads the project's files
        core, program = self.w.core, self._program
        sources = [path for path in core.workspace.files() if path.endswith(SOURCES) and not is_vendored(path)]
        texts = core.documents.texts()
        place = place_of(name, sorted(sources, key=lambda path: path != program), lambda path: project_text(core.workspace.root, texts, path))
        self.w._post(lambda: self._go_to(name, place))

    def _go_to(self, name: str, place: Place | None) -> None:
        if place is None:
            self.w.status.value = f"{name} is not in the files of this project"
            return
        at = Position(place.line, place.column)
        self.w._going.jump_to(self.w._here(), Location(place.path, Range(at, at)), "")


def _short(name: str) -> str:
    """The row has the size, the theme and three more beside it: the status bar says the whole path."""
    return name.rpartition("/")[2]


def _read(picture: str) -> page_pictures.PageImage:
    return page_pictures.image_of(read_regular(pathlib.Path(picture), _MOST_BYTES, allow_symlink=False))
