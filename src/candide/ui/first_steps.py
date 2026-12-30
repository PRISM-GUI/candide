"""What the start window shows the first time: the look, whose keys, and the agents found. Nothing has to be answered:
opening a folder goes on."""

from __future__ import annotations

from candide.core import setup
from candide.core.settings import SettingsError, SettingsStore
from candide.ui.settings_window import KEYMAPS, THEMES, apply_look


def said_of(agents: list[setup.Check]) -> str:
    there = [agent.title for agent in agents if not agent.missing]
    if there:
        return f"Agents to talk to in a project: {', '.join(there)}."
    return "No agent is installed yet: File > Set Up Tools, in a project, helps with that."


class FirstSteps:
    """Logic thread. Held by the start window, `w`: its fs_* fields."""

    def __init__(self, window, store: SettingsStore, first: bool):
        self.w, self._store = window, store
        window.fs_there.value = first
        window.fs_theme.value = THEMES[store.current.theme]
        window.fs_keymap.value = KEYMAPS[store.current.keymap]
        window.fs_agents.value = said_of(setup.agents()) if first else ""
        window.fs_theme.observe(lambda label: self._chosen("theme", THEMES, label))
        window.fs_keymap.observe(lambda label: self._chosen("keymap", KEYMAPS, label))

    def build(self, vb) -> None:
        w = self.w
        vb.visible_if(
            w.fs_there,
            lambda: vb.vstack(lambda: (
                vb.widget(w.fs_title),
                vb.form(lambda: (vb.form_row("Theme", w.fs_theme), vb.form_row("Keys of", w.fs_keymap))),
                vb.widget(w.fs_later),
                vb.widget(w.fs_agents),
            )),
        )

    def _chosen(self, name: str, labels: dict[str, str], label: str | None) -> None:
        value = next((value for value, text in labels.items() if text == label), None)
        if value is None or getattr(self._store.current, name) == value:
            return
        try:
            self._store.set(name, value)
        except (OSError, SettingsError) as error:
            self.w.message.value = f"Not saved: {error}"
        else:
            apply_look(self._store.current, compact=False)
