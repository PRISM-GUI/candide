"""The Herdr panel: the terminals Herdr keeps, on this computer and on others, opened in the Terminal panel
(docs/superpowers/specs/2026-12-23-herdr-client-design.md)."""

from __future__ import annotations

import concurrent.futures
import pathlib
import shlex
from collections.abc import Callable

from prism import icons

from candide.core import herdr
from candide.core.herdr import HERE, Follower, HerdrError, Machine, Snapshot, Terminal
from candide.ui import panel_icons

PANEL = "herdr"
THIS_COMPUTER = "This computer"
SHELL = "Shell"
# How each is started with a first prompt.
AGENTS = {"Claude Code": ["claude"], "opencode": ["opencode", "--prompt"], "Mistral Vibe": ["vibe"]}
OPEN, INTERRUPT, END, START = "Open", "Interrupt", "End…", "Start here…"
MENU = [OPEN, "-", INTERRUPT, END]
CONNECT, ADD_MACHINE, LOG_IN = "Connect", "Add a machine…", "Log in to a machine…"
MORE = [CONNECT, ADD_MACHINE, LOG_IN]
NOT_CONNECTED = "Herdr is not running. \u201c+\u201d or \u201cConnect\u201d starts it."
NOTHING = "No terminal yet. \u201c+\u201d starts an agent or a shell that goes on when Candide closes."
_LOOKS = {
    "blocked": (icons.question, "warning", "needs you"),
    "error": (icons.error, "error", "error"),
    "working": (icons.loading, "info", "working"),
    "done": (icons.pass_, "added", "done"),
}
_QUIET_LOOK = (icons.circle_large, "muted", "")
_TOLD = ("blocked", "done", "error")  # worth a line in the status bar


class HerdrTree:
    """A PRISM TreeSource: machines, and under each its terminals. A row keeps its id between changes."""

    def __init__(self) -> None:
        self._machines: list[Machine] = []
        self._terminals: dict[str, list[Terminal]] = {}
        self._ids: dict[tuple[str, str], int] = {}  # (machine, address)
        self._keys: list[tuple[str, str]] = []
        self._shown: dict[int, Machine | Terminal] = {}

    def show(self, snapshot: Snapshot) -> None:
        self._machines = [Machine(HERE, "connected"), *snapshot.machines]
        names = {machine.name for machine in self._machines}
        self._terminals = {name: [t for t in snapshot.terminals if t.machine == name] for name in names}
        self._shown = {self._id(machine.name, ""): machine for machine in self._machines}
        self._shown |= {self._id(t.machine, t.address): t for each in self._terminals.values() for t in each}

    def machine_rows(self) -> list[int]:
        return [self._id(machine.name, "") for machine in self._machines]

    def at(self, node: int | None) -> Machine | Terminal | None:
        return self._shown.get(node)

    def _id(self, machine: str, address: str) -> int:
        key = (machine, address)
        if key not in self._ids:
            self._ids[key] = len(self._keys)
            self._keys.append(key)
        return self._ids[key]

    def _under(self, node: int) -> list[Terminal]:
        machine, address = self._keys[node]
        return [] if address else self._terminals.get(machine, [])

    # What PRISM's tree asks for

    def root_count(self) -> int:
        return len(self._machines)

    def root_at(self, index: int) -> int:
        return self._id(self._machines[index].name, "")

    def child_count(self, node: int) -> int:
        return len(self._under(node))

    def child_at(self, node: int, index: int) -> int:
        terminal = self._under(node)[index]
        return self._id(terminal.machine, terminal.address)

    def has_children(self, node: int) -> bool:
        return bool(self._under(node))

    def label(self, node: int) -> str:
        row = self._shown.get(node)
        if isinstance(row, Machine):
            return row.name or THIS_COMPUTER
        return row.title if row is not None else ""

    def note(self, node: int) -> str:
        row = self._shown.get(node)
        if isinstance(row, Machine):
            return "" if row.state == "connected" else " ".join(filter(None, [row.state.replace("_", " "), row.why]))
        if row is None:
            return ""
        said = row.message or _look(row)[2] or row.status
        return "  ".join(filter(None, [said, pathlib.PurePosixPath(row.folder).name]))

    def icon(self, node: int) -> str:
        row = self._shown.get(node)
        return panel_icons.HERDR if isinstance(row, Machine) or row is None else _look(row)[0]

    def tone(self, node: int) -> str | None:
        row = self._shown.get(node)
        if isinstance(row, Machine):
            return None if row.state == "connected" else "warning"
        return _look(row)[1] if row is not None else None


def _look(terminal: Terminal) -> tuple[str, str, str]:
    return _LOOKS.get(terminal.status, _QUIET_LOOK)


def news(before: Snapshot | None, now: Snapshot) -> str:
    """What the status bar says after a change: a terminal that started to need the user, or finished."""
    if before is None:
        return ""
    was = {terminal.address: terminal.status for terminal in before.terminals}
    for terminal in now.terminals:
        if terminal.status in _TOLD and was.get(terminal.address, terminal.status) != terminal.status:
            where = f" on {terminal.machine}" if terminal.machine else ""
            message = f": {terminal.message}" if terminal.message else ""
            return f"{terminal.title}{where} {'is done' if terminal.status == 'done' else _look(terminal)[2]}{message}"
    return ""


def command_of(what: str, task: str, agents: dict[str, list[str]] = AGENTS) -> list[str]:
    """The argv for a choice of the popup: an agent with its first prompt, a shell line, or a template."""
    if what == SHELL:
        return herdr.in_login_shell(["sh", "-c", task]) if task else []
    if what in agents:
        program, *prompt = agents[what]
        return herdr.in_login_shell([program, *prompt, task] if task else [program])
    return [what, task] if task else [what]


class HerdrSide:
    """Held by the window, `w`: its hd_* fields. No panel without `hc`."""

    def __init__(self, window):
        self.w = window
        self._follower: Follower | None = None
        self._last: Snapshot | None = None
        self._known = herdr.own_agents()  # with those of the user's templates once Herdr is there
        self._worker = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="candide-herdr")
        self._folders: dict[str, str] = {}  # machine -> the folder given last
        self._opened = False  # the machines' rows were unfolded
        self.installed = herdr.program() is not None
        if not self.installed:
            return
        w = window
        w.hd_message.value = NOT_CONNECTED
        w.hd_rows.observe_activate(self._activated)
        self._menu_row: Terminal | Machine | None = None
        w.hd_menu.on_open(self._menu)
        w.hd_menu.on_choice(self._chosen)
        w.hd_more.on_choice(self._more)
        w.hd_machine.observe(self._machine_chosen)
        w.hd_target.on_submit(lambda _text: self._target_given())
        for button, act in (
            (w.hd_plus, lambda: self.ask_start(HERE)),
            (w.hd_start, self._start),
            (w.hd_cancel, lambda: setattr(w.hd_popup, "open", False)),
        ):
            button.observe(lambda _clicks, act=act: act())
        w.core.panels.add(PANEL, "Herdr", self._build_panel, area="right", icon=panel_icons.HERDR)
        self._submit(herdr.is_running, then=lambda running: self.connect() if running else None)

    def close(self) -> None:
        self._worker.shutdown(wait=False, cancel_futures=True)
        if self._follower is not None:
            self._follower.close()

    def connect(self) -> None:
        """Listens to Herdr from now on; starts it when it does not run."""
        if self._follower is None:
            self._follower = Follower(lambda snapshot: self.w._post(lambda: self.show(snapshot)))
            self._submit(herdr.known_agents, then=lambda known: setattr(self, "_known", known))

    def show(self, snapshot: Snapshot | None) -> None:
        w = self.w
        w.hd_message.value = NOT_CONNECTED if snapshot is None else "" if snapshot.terminals or snapshot.machines else NOTHING
        w.hd_has_message.value = bool(w.hd_message.value)
        if snapshot is not None and (told := news(self._last, snapshot)):
            w.status.value = told
        w.hd_source.show(snapshot or Snapshot())
        w.hd_rows.refresh()
        if snapshot is not None and not self._opened:
            self._opened = True
            for row in w.hd_source.machine_rows():
                w.hd_rows.expand(row)
        self._last = snapshot

    def agents(self) -> list[Terminal]:
        """The agents that can take something to do; one that waits for an answer cannot."""
        shown = self._last.terminals if self._last is not None else ()
        return [terminal for terminal in shown if terminal.is_agent(self._known) and terminal.status != "blocked"]

    def give(self, terminal: Terminal, text: str, refused: Callable[[], None]) -> None:
        w = self.w

        def sent(began: bool) -> None:
            w.status.value = f"{terminal.title} ({terminal.address}) has it" + ("" if began else ", but did not begin: look at its terminal")

        w.status.value = f"Sending it to {terminal.title} ({terminal.address})…"
        self._submit(herdr.prompt, terminal.address, text, then=sent, failed=refused)

    def ask_start(self, machine: str) -> None:
        """The popup that starts an agent or a shell."""
        self.connect()
        w = self.w
        names = [each.name for each in self._last.machines] if self._last is not None else []
        w.hd_machine.options = [THIS_COMPUTER, *names]
        w.hd_machine.value = machine or THIS_COMPUTER
        self._machine_chosen(w.hd_machine.value)
        w.hd_what.options = [*AGENTS, SHELL]
        w.hd_what.value = w.hd_what.value or next(iter(AGENTS))
        w.hd_popup.open = True
        self._submit(herdr.templates, then=lambda names: setattr(w.hd_what, "options", [*AGENTS, SHELL, *names]))

    def build_start(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.form(
                    lambda: (
                        vb.form_row("Machine", w.hd_machine),
                        vb.form_row("Folder", w.hd_folder),
                        vb.form_row("Run", w.hd_what),
                    )
                ),
                vb.widget(w.hd_task),
                vb.hstack(lambda: (vb.spacer(), vb.widget(w.hd_cancel), vb.widget(w.hd_start))),
            )
        )

    def build_target(self, vb) -> None:
        vb.vstack(lambda: (vb.widget(self.w.hd_target_title), vb.widget(self.w.hd_target)))

    def _build_panel(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(lambda: (vb.widget(w.hd_plus), vb.widget(w.hd_more), vb.spacer())),
                vb.visible_if(w.hd_has_message, lambda: vb.widget(w.hd_message)),
                vb.tree(w.hd_rows, detail=False, filter=True),
                vb.context_menu(w.hd_menu),
            )
        )

    def _machine_chosen(self, label: str | None) -> None:
        machine = self._machine_named(label)
        here = str(self.w.core.workspace.root) if machine == HERE else ""
        self.w.hd_folder.value = self._folders.get(machine, here)

    @staticmethod
    def _machine_named(label: str | None) -> str:
        return HERE if label in (None, THIS_COMPUTER) else label

    def _start(self) -> None:
        w = self.w
        machine, folder, what = self._machine_named(w.hd_machine.value), w.hd_folder.value.strip(), w.hd_what.value
        w.hd_popup.open = False
        self._folders[machine] = folder
        argv = command_of(what, w.hd_task.value.strip())
        w.hd_task.value = ""
        w.status.value = f"Starting {what}…"
        self._submit(herdr.start, argv, machine, folder, then=lambda address: self._started(address, what))

    def _started(self, address: str, what: str) -> None:
        self.w.status.value = f"{what} runs in {address}"
        self.open(address, what)

    def open(self, address: str, title: str) -> None:
        """In a tab of the Terminal panel, which leaves it running when closed."""
        self._in_tab(f"{title} ({address})", "attach", address)

    def _in_tab(self, name: str, *arguments: str) -> None:
        self.w._terminals.open_program(name, [herdr.program() or "hc", *arguments])

    def _activated(self, node: int) -> None:
        if isinstance(row := self.w.hd_source.at(node), Terminal):
            self.open(row.address, row.title)

    def _menu(self) -> list[str]:
        self._menu_row = row = self.w.hd_source.at(self.w.hd_rows.selected)  # the rows may change while it is open
        return [] if row is None else MENU if isinstance(row, Terminal) else [START]

    def _chosen(self, label: str) -> None:
        row = self._menu_row
        if isinstance(row, Machine):
            self.ask_start(row.name)
        elif row is None:
            return
        elif label == OPEN:
            self.open(row.address, row.title)
        elif label == INTERRUPT:
            self._call("terminal.interrupt", row, "Interrupted")
        elif label == END:
            where = f" on {row.machine}" if row.machine else ""
            self.w._terminals.ask(f"End \u201c{row.title}\u201d{where}? What it was doing is lost.", lambda: self._call("terminal.kill", row, "Ended"))

    def _call(self, method: str, terminal: Terminal, done: str) -> None:
        def then(_result) -> None:
            self.w.status.value = f"{done} {terminal.title}"

        self._submit(herdr.call, method, terminal=terminal.address, then=then)

    def _more(self, label: str) -> None:
        w = self.w
        if label == CONNECT:
            self.connect()
        elif label == ADD_MACHINE:
            self.connect()
            w.hd_target.value = ""
            w.hd_target_popup.open = True
        elif label == LOG_IN:
            names = [machine.name for machine in self._last.machines] if self._last is not None else []
            if not names:
                w.status.value = "Herdr knows no other machine yet"
                return
            w._choose(names, lambda name: self._in_tab(f"Log in to {name}", "machine", "login", name), "Log in to which machine?")

    def _target_given(self) -> None:
        """hc asks for passwords and before it installs itself there: in a terminal, where it can."""
        w = self.w
        target = w.hd_target.value.strip()
        w.hd_target_popup.open = False
        try:
            (word,) = shlex.split(target)
        except ValueError:
            word = ""
        if not word or word.startswith("-"):
            w.status.value = "Write the machine as for ssh: user@host, or a Host of your ssh config"
            return
        self._in_tab(f"Add {word}", "machine", "add", word)

    def _submit(self, call, *args, then, failed: Callable[[], None] | None = None, **more) -> None:
        def done(future: concurrent.futures.Future) -> None:
            if not future.cancelled():
                self.w._post(lambda: self._done(future, then, failed))

        self._worker.submit(call, *args, **more).add_done_callback(done)

    def _done(self, future: concurrent.futures.Future, then, failed: Callable[[], None] | None) -> None:
        try:
            result = future.result()
        except (HerdrError, OSError, KeyError) as error:
            self.w.status.value = f"Herdr: {error}"
            if failed is not None:
                failed()
            return
        then(result)
