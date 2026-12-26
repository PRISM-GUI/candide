"""The user's own commands: the list one picks from, and the form that keeps one. Held by the window, `w`: its oc_* fields.
UI thread."""

from __future__ import annotations

import functools

import prism

from candide.core.own_commands import OwnCommand

_NEW = "New Command\u2026"
_ASKED = "Enter runs one. A right click changes or removes it"


class OwnCommandsSide:
    def __init__(self, window):
        self.w = window
        self._changed: str | None = None  # the name of the one the form shows; None: a new one
        for field in (window.oc_name, window.oc_line, window.oc_folder):
            field.observe(lambda _text: self._check())
            field.on_submit(lambda _text: self._save_and_run())
        window.oc_cancel.observe(lambda _clicks: setattr(window.oc_popup, "open", False))
        window.oc_save.observe(lambda _clicks: self.save())
        window.oc_run.observe(lambda _clicks: self._save_and_run())

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.form(
                    lambda: (
                        vb.form_row("Name", w.oc_name),
                        vb.form_row("Command", w.oc_line),
                        vb.form_row("Folder", w.oc_folder),
                        prism.has_terminal and vb.form_row("", w.oc_terminal),
                    )
                ),
                vb.widget(w.oc_note),
                vb.hstack(
                    lambda: (
                        vb.spacer(),
                        vb.widget(w.oc_cancel),
                        vb.enabled_if(w.oc_ready, lambda: vb.hstack(lambda: (vb.widget(w.oc_save), vb.widget(w.oc_run)))),
                    )
                ),
            )
        )

    # Running

    def choose(self) -> None:
        """The form at once while there is none."""
        kept = self.w.core.own_commands.all()
        if not kept:
            self.show()
            return
        rows = {_row(name, command): name for name, command in kept.items()}
        menus = {
            row: [("Change\u2026", functools.partial(self.show, name)), ("Remove", functools.partial(self.remove, name))] for row, name in rows.items()
        }
        self.w._quick.choose([*((row, functools.partial(self.run, name)) for row, name in rows.items()), (_NEW, self.show)], _ASKED, menus)

    def actions(self) -> list[tuple[str, object]]:
        """For the command palette."""
        return [(f"My Command: {_row(name, command)}", functools.partial(self.run, name)) for name, command in self.w.core.own_commands.all().items()]

    def run(self, name: str) -> None:
        w = self.w
        command = w.core.own_commands.all().get(name)
        if command is not None and command.terminal and prism.has_terminal and w.core.programs is not None:
            w._runs.start_in_terminal(name, lambda: w.core.programs.own_program(name))
            return
        w._runs.not_in_terminal()
        w._run_command("run.own", worker=w.core.builder, name=name)

    def remove(self, name: str) -> None:
        line = self.w.core.own_commands.all()[name].line
        self.w.core.own_commands.forget(name)
        self.w.status.value = f"Removed {name}: {line}"

    # The form

    def show(self, name: str | None = None) -> None:
        w = self.w
        command = w.core.own_commands.all().get(name, OwnCommand("")) if name is not None else OwnCommand("")
        self._changed = name
        w.oc_name.value, w.oc_line.value = name or "", command.line
        w.oc_folder.value, w.oc_terminal.value = command.folder, command.terminal
        self._check()
        w.oc_popup.open = True
        (w.oc_name if name is None else w.oc_line).focus()

    def _typed(self) -> OwnCommand:
        w = self.w
        return OwnCommand(w.oc_line.value.strip(), w.oc_folder.value.strip(), w.oc_terminal.value)

    def _wrong(self) -> str:
        w, name = self.w, self.w.oc_name.value.strip()
        if name and name != self._changed and name in w.core.own_commands.all():
            return f"There is a command {name} already"
        try:
            self._typed().cwd(w.core.workspace.root)
        except ValueError as error:
            return f"{error}"
        return ""

    def _check(self) -> bool:
        w = self.w
        w.oc_note.value = self._wrong()
        w.oc_ready.value = not w.oc_note.value and bool(w.oc_name.value.strip() and w.oc_line.value.strip())
        return w.oc_ready.value

    def save(self) -> bool:
        if not self._check():
            return False
        w, name = self.w, self.w.oc_name.value.strip()
        w.core.own_commands.keep(name, self._typed(), instead_of=self._changed)
        w.oc_popup.open = False
        w.status.value = f"Kept {name}: it is in Run > My Commands\u2026, and in the command palette"
        return True

    def _save_and_run(self) -> None:
        if self.save():
            self.run(self.w.oc_name.value.strip())


def _row(name: str, command: OwnCommand) -> str:
    """What runs is always seen before it does."""
    return f"{name} \u2014 {command.line}"
