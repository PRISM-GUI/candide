"""The form that sets up a build folder: its name, the kind of build, the machine it is for, and the project's own options with
what they are worth until one changes them."""

from __future__ import annotations

import logging
from collections.abc import Callable

import prism
from prism import icons

from candide.core.build_sources import TOP, named_in
from candide.core.trust import Trust
from candide.plugins.setup_choices import SetupChoices

_LOGGER = logging.getLogger(__name__)
BUILDTYPES = ["debug", "debugoptimized", "release", "plain"]
_ANOTHER = "Another file\u2026"
_NO_PRESET = "No preset"
_MACHINE_FILES = [("Machine files", "*.ini *.txt"), ("All files", "*")]
_TOOLCHAIN_FILES = [("Toolchain files", "*.cmake"), ("All files", "*")]
_READING = "Reading the project's options\u2026"
_UNTRUSTED = "The options of the project are listed here once the folder is trusted"
_ASKED_ABOVE = ("buildtype", "debug", "optimization", "CMAKE_BUILD_TYPE")  # the kind of build says them


class SetupForm:
    """Held by the window's MesonSide: the window's setup_* fields."""

    def __init__(self, window, side):
        self.w, self._side = window, side
        self._buildtype = BUILDTYPES[0]
        self._source = ""  # the folder to set up, "" for the only one
        self._after: Callable[[], object] | None = None  # what waits for the folder of the open form
        self._rows: dict[str, tuple] = {}  # a machine file: its name, and the button that takes it out again
        self._waits = self._saw_folders = False  # whether it was submitted while the project was read; and with the choice of the folder in sight
        self._shown = 0  # how many times: an answer asked for an earlier one is dropped
        window.setup_by_meson.value = side.system != "cmake"
        window.setup_cross_title.value = "Toolchain file" if side.system == "cmake" else "Machine it builds for (cross files)"
        window.setup_buildtype.observe(self._buildtype_changed)
        window.setup_add_native.observe(lambda _name: self._add(window.setup_add_native, window.setup_native))
        window.setup_add_cross.observe(lambda _name: self._add(window.setup_add_cross, window.setup_cross))
        window.setup_template.observe(lambda _clicks: self._new_machine_file())
        window.setup_preset.observe(self._preset_changed)
        window.setup_source.observe(self._source_changed)
        window.setup_go.observe(lambda _clicks: self.submit())
        for field in (window.setup_name, window.setup_options):
            field.on_submit(lambda _text: self.submit())
        window.setup_cancel.observe(lambda _clicks: setattr(window.setup_popup, "open", False))

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.setup_title),
                vb.visible_if(w.setup_has_presets, lambda: vb.widget(w.setup_preset)),
                vb.visible_if(w.setup_by_hand, lambda: (
                    vb.visible_if(w.setup_has_sources, lambda: vb.hstack(lambda: (vb.widget(w.setup_source), vb.spacer()))),
                    vb.hstack(w.setup_name, w.setup_buildtype),
                    vb.widget(w.setup_cross_title),
                    vb.hstack(lambda: (vb.widget(w.setup_add_cross), vb.spacer())),
                    vb.visible_if(w.setup_has_cross, lambda: self._build_files(vb, w.setup_cross)),
                    vb.visible_if(w.setup_by_meson, lambda: (
                        vb.widget(w.setup_native_title),
                        vb.hstack(lambda: (vb.widget(w.setup_add_native), vb.widget(w.setup_template), vb.spacer())),
                        vb.visible_if(w.setup_has_native, lambda: self._build_files(vb, w.setup_native)),
                    )),
                    vb.widget(w.setup_said),
                    vb.visible_if(w.setup_has_options, lambda: vb.table(w.setup_table, filter=True, stretch=0)),
                    vb.widget(w.setup_options),
                )),
                vb.hstack(lambda: (vb.spacer(), vb.widget(w.setup_cancel), vb.widget(w.setup_go))),
            )
        )

    def _build_files(self, vb, files) -> None:
        def row(part, name: str) -> None:
            said, out = self._row(files, name)
            part.hstack(lambda: (part.widget(said), part.widget(out), part.spacer()))

        vb.each(files, row)

    def _row(self, files, name: str) -> tuple:
        which = "native" if files is self.w.setup_native else "cross"
        if (made := self._rows.get(f"{which}:{name}")) is None:
            at = len(self._rows)
            said = self.w.new_field(prism.label(name), f"setup_file_{at}")
            out = self.w.new_field(prism.button(icons.close, flat=True, tooltip="Without this file"), f"setup_file_{at}_out")
            out.observe(lambda _clicks: self._take_out(files, name))
            made = self._rows[f"{which}:{name}"] = (said, out)
        return made

    def _take_out(self, files, name: str) -> None:
        files.replace_all([each for each in files.to_list() if each != name])
        self._files_changed()

    def show(self, then: Callable[[], object] | None = None) -> None:
        w = self.w
        self._after = then
        self._waits = False
        self._shown += 1
        w.setup_buildtype.value = BUILDTYPES[0]
        self._source = ""
        w.setup_name.value = f"build-{BUILDTYPES[0]}"
        for files in (w.setup_native, w.setup_cross):
            files.replace_all([])
        self._files_changed()
        w.setup_options.value = ""
        self._offer(SetupChoices())
        w.setup_said.value = _READING
        self._ask()
        w.setup_popup.open = True
        w.setup_name.focus()

    def _ask(self) -> None:
        """On a worker: Meson is run to answer."""
        asked = self._shown
        name = self._side.command("setup_choices")
        if name not in {info.name for info in self.w.core.commands.list()}:
            self.w.setup_said.value = ""
            return
        future = self.w._runner.submit(self.w.core.commands.run, name, **({"source": self._source} if self._source else {}))

        def arrived() -> None:
            if asked != self._shown:
                return
            try:
                self._offer(future.result())
            except Exception:  # the form still sets a folder up
                _LOGGER.warning("cannot read what the project offers", exc_info=True)
                self.w.setup_said.value = ""

            waited, self._waits = self._waits, False
            if waited and self.w.setup_popup.open and (self._saw_folders or not self.w.setup_has_sources.value):
                self.submit()  # else the choice of the folder has just come up

        future.add_done_callback(lambda _done: self.w._post(arrived))

    def _offer(self, choices: SetupChoices) -> None:
        w = self.w
        self._offer_sources(choices.sources)
        w.setup_add_native.options = [*choices.native_files, _ANOTHER]
        w.setup_add_cross.options = [*choices.cross_files, _ANOTHER]
        if choices.cross and not w.setup_cross.to_list():
            w.setup_cross.push(choices.cross)
            self._files_changed()
        w.setup_has_presets.value = bool(choices.presets)
        w.setup_preset.options = [_NO_PRESET, *choices.presets]
        w.setup_preset.value = choices.preset or _NO_PRESET
        options = [option for option in choices.options if option.name not in _ASKED_ABOVE]
        w.setup_table_source.show(options)
        w.setup_table.refresh()
        w.setup_has_options.value = bool(options)
        own = sum(option.section == "user" and ":" not in option.name for option in options)
        w.setup_said.value = f"Options ({own} of the project)" if own else "Options" if options else "" if Trust().trusts(w.core.workspace.root) else _UNTRUSTED

    def _offer_sources(self, sources: tuple[str, ...]) -> None:
        w = self.w
        w.setup_has_sources.value = len(sources) > 1
        if sources and not self._source:
            shown = next((source for source in sources if (w._path or "").startswith(f"{source}/")), sources[0])
            w.setup_source.options = list(sources)
            w.setup_source.value = shown
            self._source_changed(shown)  # it may be the one of the last time

    def _source_changed(self, source) -> None:
        """Its options are asked for, but for the first, those just read."""
        if not source or source == self._source:
            return
        w, before, self._source = self.w, self._source, source
        name = f"build-{self._buildtype}"
        if w.setup_name.value == named_in(before or TOP, name):  # else one the user chose
            w.setup_name.value = named_in(source, name)
        if before or w.setup_has_sources.value:
            self._shown += 1
            w.setup_said.value = _READING
            self._ask()

    def _preset_changed(self, name) -> None:
        self.w.setup_by_hand.value = name in (None, _NO_PRESET)

    def _buildtype_changed(self, buildtype) -> None:
        # The name follows the build type until the user names the folder themselves.
        source = self._source or TOP
        if buildtype and self.w.setup_name.value == named_in(source, f"build-{self._buildtype}"):
            self.w.setup_name.value = named_in(source, f"build-{buildtype}")
        self._buildtype = buildtype or self._buildtype

    def _add(self, choice, files) -> None:
        """What was picked goes in the list, and the choice is ready for the next one."""
        name, choice.value = choice.value, None
        if name == _ANOTHER:
            self._choose_file(files)
        elif name is not None and name not in files.to_list():
            files.push(name)
            self._files_changed()

    def _files_changed(self) -> None:
        self.w.setup_has_native.value = bool(self.w.setup_native.to_list())
        self.w.setup_has_cross.value = bool(self.w.setup_cross.to_list())

    def _choose_file(self, files) -> None:
        def chosen(paths, error) -> None:
            if error:
                self.w.status.value = f"Cannot choose a file: {error}"
            for path in paths:
                files.push(path)
            self._files_changed()

        by_meson = self._side.system == "meson"
        prism.choose_files(
            chosen,
            kind="open_many" if by_meson else "open",
            title="Machine files" if by_meson else "Toolchain file",
            filters=_MACHINE_FILES if by_meson else _TOOLCHAIN_FILES,
        )

    def _new_machine_file(self) -> None:
        if "meson.machine_template" not in {info.name for info in self.w.core.commands.list()}:
            self.w.status.value = "Only Meson has machine files"
            return
        path = self.w.core.commands.run("meson.machine_template", name=self.w.setup_name.value)
        self.w.setup_native.push(path)
        self._files_changed()
        self.w._open(path)

    def submit(self) -> None:
        w = self.w
        if w.setup_said.value == _READING:
            self._waits, self._saw_folders = True, w.setup_has_sources.value
            return
        w.setup_popup.open = False
        command, asked = self._asked()
        made = w._run_command(command, worker=w.core.builder, **asked)
        then, self._after = self._after, None
        if then is not None:
            made.add_done_callback(lambda _done: w._post(lambda: self._side.model() is not None and then()))

    def _asked(self) -> tuple[str, dict]:
        """The command and its arguments."""
        w = self.w
        if not w.setup_by_hand.value:
            return "cmake.setup_preset", {"name": w.setup_preset.value, **({"source": self._source} if w.setup_has_sources.value else {})}
        changed = [f"{name}={value}" for name, value in w.setup_table_source.pending.items()]
        return self._side.command("setup"), {
            "name": w.setup_name.value.strip(),
            "buildtype": w.setup_buildtype.value or BUILDTYPES[0],
            "native_files": w.setup_native.to_list(),
            "cross_files": w.setup_cross.to_list(),
            "options": [*changed, *w.setup_options.value.split()],
            **({"source": self._source} if w.setup_has_sources.value else {}),
        }
