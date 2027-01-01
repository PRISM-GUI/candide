"""The window's Agents panel: a tab per session, the shown session's header, its chat (tool lines included),
the prompt, and the popup that starts a session. Events and approval questions arrive on agent
threads and are posted to the logic thread, where the window's ag_* fields are set. Starting,
stopping and merging run on the window's command worker."""

from __future__ import annotations

import concurrent.futures
import functools
import logging
import pathlib
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace

import prism

from candide.agents import remote, worktree
from candide.agents.conversation import Waiting
from candide.agents.history import Past
from candide.agents.issue_prompt import Task
from candide.agents.known_places import KnownPlaces
from candide.agents.diffs import unified
from candide.agents.events import (
    Answered,
    ApprovalAsk,
    Command,
    Commands,
    Diff,
    Led,
    Option,
    OptionsChanged,
    PermissionAsk,
    Prompted,
    Quota,
    SessionEnded,
    ToolCall,
    TurnEnded,
    Usage,
    approval_key,
    permission_key,
)
from candide.core.agents import load_agents
from candide.core.herdr import Terminal
from candide.plugins.git import inside_repository
from candide.plugins.github import GitHub
from candide.ui import panel_icons
from candide.agents.progress import Progress, progress_line
from candide.ui.agent_activity import Activity, status_line, tab_mark, tab_tone
from candide.ui.agent_completion import PromptCompletion, mentioned
from candide.ui.agent_attachments import Attachments, images_of, paths_of
from candide.ui.prism_features import prism_has
from candide.ui.files import DraggedFiles
from candide.ui.agent_status import CATEGORIES, OTHERS, Sets, menus_of, options_text, usage_text, value_names
from candide.ui.agent_transcript import OUTPUT_LINK, THINKING_LINK, Transcript, approval_line, chat_tones
from candide.ui.chat_pictures import ChatPictures
from candide.ui.context_menus import selected_text
from candide.ui.meson_panel import Items
from candide.ui.quick_open import distinct
from candide.ui.start_window import shown
from candide.ui.task_takers import conversations, terminals, told_elsewhere

_LOGGER = logging.getLogger(__name__)
MORE = "⋯"
NEW_SESSION = "New session"
THIS_COMPUTER = "This computer"
_ANOTHER = "Another machine\u2026"
_ELSEWHERE_NOTE = (
    "A machine of your ssh configuration and a clone of this project there. The agent must be installed and logged in there, and "
    "ssh must need no password."
)
NO_SESSION = "No agent session: press + to start one"
_DIFF_LINK = "diff:"
_ASK_BUTTONS = 4  # with more answers than that, the last button lists them all
_HOLD_SECONDS = 0.5  # how often a chat held for a selection looks whether it is gone
_MORE_ANSWERS = "More\u2026"
_FILES_SHOWN = 20
# What the ⋯ menu runs on the Sessions object, by item; Close and Review are the panel's own.
_SESSION_CALLS = {"Merge": "merge", "Discard": "discard", "Stop": "stop"}
_READ_SECONDS = 2.0


def _answer(future: concurrent.futures.Future, call: Callable[[str], object], name: str) -> None:
    if not future.set_running_or_notify_cancel():
        return
    try:
        future.set_result(call(name))
    except Exception as error:  # the agent's thread is told
        future.set_exception(error)
_SETTLE_SECONDS = 0.4  # after an answer: a click meant for the old item must not hit the next
THIS_FOLDER, OWN_COPY = "This folder", "Its own copy"
_PLACES = {THIS_FOLDER: "folder", OWN_COPY: "worktree"}  # as sessions.open calls them
_PLACE_NOTES = {
    THIS_FOLDER: "It changes the files you have here, beside what you do.",
    OWN_COPY: "It starts from your last commit, on a branch of its own. You look at its changes, then merge or discard them.",
}
_UNCOMMITTED = "uncommitted changes in:"  # Merge's refusal, worktree.merge
_KEEP_ALL_HINT = "; commit them first, or use Keep all to bring the agent's changes in beside them"


def past_label(past: Past) -> str:
    when = time.strftime("%d %b %H:%M", time.localtime(past.when))
    return f"{past.title}  ({past.worktree or past.agent}, {when})"


def _name_of(place: str) -> str:
    return next(name for name, each in _PLACES.items() if each == place)


def _nothing() -> None:
    pass


def published_text(files: tuple[str, ...]) -> str:
    more = f"\n… and {len(files) - _FILES_SHOWN} more: see Review" if len(files) > _FILES_SHOWN else ""
    listed = ", ".join(files[:_FILES_SHOWN])
    return f"Publishes {len(files)} file{'s' if len(files) != 1 else ''}: {listed}{more}"


def merge_message(message: str, reviewing: bool) -> str:
    """Merge refuses files with uncommitted changes, the user's own or those a Keep made: during
    a review it points to Keep all, which works around either."""
    return message + _KEEP_ALL_HINT if reviewing and message.startswith(_UNCOMMITTED) else message


class ActionRows(Items):
    """Rows whose one-character buttons each run a callable: the Agents panel's leftover
    worktrees and reviewed files."""

    def __init__(self) -> None:
        super().__init__()
        self._glyphs: list[list[str]] = []
        self._buttons: list[list[Callable[[], None]]] = []

    def show_rows(
        self,
        rows: list[tuple[str, list[tuple[str, Callable[[], None]]]]],
        activations: list[Callable[[], None]] | None = None,
    ) -> None:
        self._glyphs = [[glyph for glyph, _ in buttons] for _, buttons in rows]
        self._buttons = [[call for _, call in buttons] for _, buttons in rows]
        self.show(
            [label for label, _ in rows],
            activations if activations is not None else [_nothing for _ in rows],
        )

    def actions(self, node: int) -> list[str] | None:
        return self._glyphs[node] or None

    def run_action(self, node: int, index: int) -> None:
        self._buttons[node][index]()


def diff_text(diffs: tuple[Diff, ...]) -> str:
    return "".join(unified(diff.path, diff.old, diff.new) for diff in diffs)


def header_text(view: SessionView | None) -> str:
    if view is None:
        return NO_SESSION
    where = f"branch {view.branch}" if view.branch else "this folder" if view.place == "folder" else view.place
    if view.machine:
        where += f" on {view.machine}"
    if view.project:
        where += f" of {view.project}"
    if view.base:
        where += f", {view.base}"
    count = len(view.changed)
    changes = f" · {count} file{'s' if count != 1 else ''} changed" if count else ""
    return f"{where}{changes}"


@dataclass
class Pending:
    """A question waiting for the user: its card's key, what is asked, the answers' names."""

    key: str
    text: str
    names: tuple[str, ...]
    kind: str  # "permission" or "approval"


def waiting_text(waiting: Sequence[Waiting]) -> str:
    more = f"  (+{len(waiting) - 1})" if len(waiting) > 1 else ""
    return f"Next: {waiting[0].text.partition(chr(10))[0]}{more}" if waiting else ""


def lead_note(view: SessionView, leads: int) -> str:
    """Whom a session answers to, and how many it leads: sub-agents started with agents.start."""
    note = f" · for {view.leader}" if view.leader is not None else ""
    return note + (f" · leads {leads} agent{'s' if leads > 1 else ''}" if leads else "")


@dataclass
class SessionView:
    id: int
    title: str
    place: str
    branch: str
    transcript: Transcript = field(default_factory=Transcript)
    busy: bool = False
    changed: set[str] = field(default_factory=set)
    asks: dict[str, PermissionAsk] = field(default_factory=dict)
    approvals: dict[str, ApprovalAsk] = field(default_factory=dict)
    diffs: dict[str, tuple[Diff, ...]] = field(default_factory=dict)
    pending: list[Pending] = field(default_factory=list)
    options: tuple[Option, ...] = ()
    commands: tuple[Command, ...] = ()
    usage: Usage | None = None
    unread: bool = False  # it ended a turn while another one was shown
    activity: Activity = field(default_factory=Activity)
    progress: Progress = field(default_factory=Progress)
    doing: str = ""  # a worker's task, in a few words
    project: str = ""  # the name of the other project it works in; "" for this one
    machine: str = ""  # the other computer it works on
    leader: int | None = None  # the session of the agent that started it
    base: str = ""  # where its work began, when an agent started it: "from main"

    def __post_init__(self) -> None:
        if self.title:  # the chat names it above its words
            self.transcript.agent = self.title

    @property
    def label(self) -> str:
        doing = f" · {self.doing}" if self.doing else ""
        return f"{self.id}: {self.title}{doing}"

    def apply(self, event: object, now: float | None = None) -> None:
        """`now`: by time.time(), of an event that happens now; None for one read again."""
        self.progress.apply(event, now)
        if isinstance(event, Led):
            self.leader, self.base = event.by, event.base
            self.transcript.add(event)
        elif isinstance(event, OptionsChanged):
            self.options = event.options
        elif isinstance(event, Commands):
            self.commands = event.commands
        elif isinstance(event, Usage):
            self.usage = event
        elif not isinstance(event, Quota):  # the account's: the panel keeps it
            self._chat(event)

    def _chat(self, event: object) -> None:
        self.transcript.add(event)
        self.activity.apply(event)
        if isinstance(event, Prompted):
            self.busy = True
        elif isinstance(event, ToolCall):
            self.changed |= {diff.path for diff in event.diffs}
            self.diffs[event.id] = event.diffs
        elif isinstance(event, PermissionAsk):
            self._permission(event)
        elif isinstance(event, ApprovalAsk):
            key = approval_key(event.id)
            self.approvals[key] = event
            self.pending.append(Pending(key, f"Run {approval_line(event)}", ("Allow", "Deny"), "approval"))
        elif isinstance(event, Answered):
            self.answered(event.key)
        elif isinstance(event, TurnEnded):
            self.busy = False
            self._abandon("permission", "cancelled")
        elif isinstance(event, SessionEnded):
            self.busy = False
            self.options, self.commands = (), ()
            self._abandon(None, "session ended")

    def _abandon(self, kind: str | None, reason: str) -> None:
        """The agent no longer waits for these answers: say so on their cards."""
        for item in [item for item in self.pending if kind in (None, item.kind)]:
            self.transcript.resolve(item.key, reason)
            self.answered(item.key)

    def _permission(self, event: PermissionAsk) -> None:
        key = permission_key(event.id)
        self.asks[key] = event
        self.answered(key)
        if not event.auto:
            names = tuple(name for _id, name, _kind in event.options)
            if len(names) > _ASK_BUTTONS:
                _LOGGER.warning("%d options offered, only %d shown", len(names), _ASK_BUTTONS)
            self.pending.append(Pending(key, event.title, names, "permission"))

    def answered(self, key: str) -> None:
        self.pending = [item for item in self.pending if item.key != key]


class AgentsSide:
    """Held by the window, `w`: reads and sets its ag_* fields. `sessions` is `core.agents`,
    None for a folder that is not trusted: then there is no panel."""

    def __init__(self, window):
        self.starting: list[Task] = []  # those whose session is being made
        self.w = window
        self.sessions = window.core.agents
        self._views: dict[int, SessionView] = {}
        self._quotas: dict[str, Quota] = {}  # by agent: the limits are the account's
        self._agent_names: dict[str, str] = {}
        self._past: dict[str, Past] = {}  # by label, in the new-session popup
        self._projects: dict[str, pathlib.Path | None] = {}  # by label; None for this one
        self._task: Task | None = None  # what the new-session popup is open for
        self._takers: dict[str, int | Terminal] = {}  # who can take it without a new agent, by label
        self._leftovers: list = []
        self._opening = 0  # sessions asked for that are not there yet
        self._sent_early = False  # Enter in the prompt before there was a session: it gets the text
        self._current: int | None = None
        self._tabbed: set[int] = set()  # the sessions with a tab, as last shown
        self._keyed = False  # the tabs' items are the sessions' ids, their titles apart (`_place_tabs`)
        self._titled: dict[int, str] = {}  # each tab's title, as last shown
        self._ticking: threading.Timer | None = None  # until the shown agent's time is said again
        self._stopped = False  # a tick posted before the end starts no other
        self._showing = False
        self._ask = tuple(
            (getattr(window, f"ag_ask_{i}"), getattr(window, f"ag_ask_show_{i}"))
            for i in range(_ASK_BUTTONS)
        )
        self._ask_clicks = [0] * _ASK_BUTTONS
        self._menus = {
            name: (getattr(window, f"ag_{name}"), getattr(window, f"ag_{name}_show"))
            for name in (*CATEGORIES, OTHERS)
        }
        self._menu_items: dict[str, list[dict]] = {name: [] for name in self._menus}
        self._menu_sets: dict[str, Sets] = {name: {} for name in self._menus}
        self._settled_at = 0.0
        self._closed: set[int] = set()
        self._to_render: set[int] = set()
        self._discarding: Callable[[], None] = _nothing
        # Their own worker: a first install of an adapter takes minutes, and the command
        # worker is shared with the palette.
        self._opener = concurrent.futures.ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="candide-agents"
        )
        self._unobserve: Callable[[], None] = lambda: None
        if self.sessions is None:
            return
        self._unobserve = window.core.settings.observe(lambda _now: window._post(self._render))  # the chat's tones
        window.core.panels.add("agents", "Agents", self.build_panel, area="right", icon=panel_icons.AGENTS)
        self._show_running()
        self._fill_new_popup()
        self._wire()
        self._wire_leftovers()

    def _show_running(self) -> None:
        """The sessions of the project, with all they said while another window was here, or none."""
        self.w._post(lambda: [self._view(running.id) for running in self.sessions.running()])
        self.sessions.connect(self._event_from_thread, self.read_unsaved, past=self._past_from_thread, write_file=self.write_unsaved)
        self.w._post(self._caught_up)

    def _caught_up(self) -> None:
        if self._current is None and self._views:
            self._select(next(iter(self._views)))
        if any(view.pending for view in self._views.values()):
            self.w._reveal_panel("agents")

    def _wire(self) -> None:
        w = self.w
        w.ag_shown.observe(self._tab_picked)
        for observe in (w.ag_tabs.observe_remove, w.ag_tabs.observe_insert, w.ag_tabs.observe_update):
            observe(lambda *_told: self._tabs_changed())
        for observe in (w.ag_tabs.observe_remove, w.ag_tabs.observe_insert):
            observe(lambda *_told: w._post(w._menu_bar.refresh))  # an item for each tab
        w.ag_auto.observe(self._auto_changed)
        w.ag_past.observe(self._past_chosen)
        w.ag_project.observe(self._project_chosen)
        w.ag_agent.observe(lambda _label: self._show_new_rows())
        w.ag_machine.observe(lambda _label: self._show_new_rows())
        w.ag_place.observe(lambda _label: self._show_new_rows())
        w.ag_more.on_choice(self._more_chosen)
        self._completion = PromptCompletion(w, self._commands, lambda: w._github.titles() if w._github else {})
        self._attachments = Attachments(w, self._image_refusal)
        # simplify: PRISM 0.1.18 tells only the window of a drop, and pastes copied files as their names' text; a later
        # one tells the prompt of both. Before it, only pictures dropped on the window go with the prompt.
        if (hook := getattr(w.ag_prompt, "on_files_dropped", None)) is not None:
            hook(self._attachments.dropped_on_prompt)
        if (hook := getattr(w.ag_prompt, "on_paste_files", None)) is not None:
            hook(lambda paths: self.attach([pathlib.Path(path) for path in paths]))
        w.ag_prompt.on_submit(self._prompt_entered)
        for name, (menu, _show) in self._menus.items():
            menu.on_choice(lambda label, name=name: self._option_chosen(name, label))
        w.ag_transcript.set_link_click(self.link_clicked)
        self._drawn: tuple[int | None, str] = (None, "")  # the session and the chat last drawn
        self._held = False  # a chat that changed waits for the user's selection to go
        self._pictures = ChatPictures(w.ag_transcript, w.ag_menu, w._post, lambda text: setattr(w.status, "value", text), w.light)
        for index, (button, _show) in enumerate(self._ask):
            button.observe(lambda clicks, index=index: self._ask_clicked(index, clicks))
        for button, act in (
            (w.ag_discard_yes, self._discard_confirmed),
            (w.ag_discard_no, lambda: setattr(w.ag_discard_popup, "open", False)),
            (w.ag_plus, self._plus),
            (w.ag_start, self._start_clicked),
            (w.ag_cancel, self._cancel_turn),
            (w.ag_next_back, self._take_back),
            (w.ag_cancel_new, self._not_started),
        ):
            button.observe(lambda _clicks, act=act: act())

    def _past_chosen(self, label: str | None) -> None:
        self._show_new_rows()

    def _show_new_rows(self) -> None:
        """Only what the choices above leave to choose."""
        w = self.w
        is_new, taker = w.ag_past.value not in self._past, self._takers.get(w.ag_agent.value)
        w.ag_is_new.value = is_new
        w.ag_projects_show.value = is_new and self._task is None and len(self._projects) > 1
        may_leave = is_new and taker is None and OWN_COPY in w.ag_place.options and self._projects.get(w.ag_project.value) is None
        elsewhere = may_leave and w.ag_machine.value != THIS_COMPUTER
        w.ag_machine_show.value = may_leave
        w.ag_place_show.value = is_new and taker is None and not elsewhere
        w.ag_place_note.value = _PLACE_NOTES.get(w.ag_place.value, "")
        w.ag_elsewhere_show.value = elsewhere and w.ag_machine.value == _ANOTHER
        w.ag_elsewhere_noted.value = elsewhere and bool(w.ag_elsewhere_note.value)
        w.ag_new_auto_show.value = not isinstance(taker, Terminal)
        w.ag_unasked.value = isinstance(taker, Terminal) and self._task is not None and self._task.from_outside
        w.ag_start.text = "Start" if taker is None else "Send"

    def _project_chosen(self, label: str | None) -> None:
        elsewhere = self._projects.get(label) is not None
        self.w.ag_place.options = [OWN_COPY] if elsewhere else self._places()
        self.w.ag_place.value = OWN_COPY if elsewhere else _name_of(self.sessions.default_place())
        self._show_new_rows()

    def _places(self) -> list[str]:
        return list(_PLACES) if inside_repository(self.w.core.workspace.root) else [THIS_FOLDER]

    def start(self) -> None:
        if self.sessions is not None:
            self._submit(self._read_leftovers, then=self._show_leftovers)

    def build_panel(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.visible_if(w.ag_has_left, lambda: self._build_leftovers(vb)),
                vb.hstack(
                    lambda: (
                        vb.widget(w.ag_plus),
                        vb.widget(w.ag_more),
                        vb.widget(w.ag_auto),
                    )
                ),
                vb.visible_if(w.ag_none, lambda: vb.widget(w.ag_header)),
                # The chat is the tab's page: a page of its own would take half the panel, empty.
                self._place_tabs(vb),
                vb.visible_if(
                    w.ag_activity_show,
                    lambda: vb.vstack(lambda: (vb.visible_if(w.ag_busy, lambda: vb.widget(w.ag_working)), vb.widget(w.ag_activity))),
                ),
                vb.visible_if(w.ag_ask_has, lambda: self._build_ask(vb)),
                vb.visible_if(
                    w.ag_next_show, lambda: vb.hstack(lambda: (vb.widget(w.ag_next_back), vb.widget(w.ag_next)))
                ),
                vb.visible_if(w.ag_attached_show, lambda: self._attachments.build(vb)),
                vb.hstack(
                    lambda: (
                        self._place_prompt(vb),
                        vb.visible_if(w.ag_busy, lambda: vb.widget(w.ag_cancel)),
                    )
                ),
                vb.visible_if(w.ag_matches_show, lambda: self._completion.build(vb)),
                vb.hstack(lambda: self._build_options(vb)),
                vb.visible_if(w.ag_usage_show, lambda: vb.widget(w.ag_usage)),
            )
        )

    def _place_prompt(self, vb) -> None:
        """A file dragged from the file tree onto it goes with the next message."""
        w = self.w
        try:
            vb.widget(w.ag_prompt, drop=self._files_dragged, accepts=DraggedFiles)
        except TypeError:
            # simplify: a PRISM without drags between widgets (0.1.18 and before) takes none: the tree's menu attaches.
            vb.widget(w.ag_prompt)

    def _files_dragged(self, dragged: DraggedFiles, _x: float, _y: float) -> None:
        self.attach(list(dragged.paths))

    def _place_tabs(self, vb) -> None:
        """A tab per session, whose item is its id: its title changes and the chat's page stays, with its scroll and
        selection."""
        w = self.w
        try:
            vb.document_tabs(w.ag_tabs, w.ag_shown, self._build_page, title=self._title_of_item)
            self._keyed = True
        except TypeError:
            # simplify: with a PRISM whose tabs take no title (0.1.18 and before), the items are the titles, and each
            # change of one builds the page again; drop this once the least PRISM Candide takes has `title=`.
            vb.document_tabs(w.ag_tabs, w.ag_shown, self._build_page)

    def _build_page(self, vb, _item: str) -> None:
        """The shown session's: the tabs have one page."""
        w = self.w
        vb.widget(w.ag_header)
        vb.visible_if(w.rv_active, lambda: w._review.build_section(vb))
        vb.vstack(lambda: (vb.text_view(w.ag_transcript, follow_tail=True), vb.context_menu(w.ag_menu)))

    def _build_options(self, vb) -> None:
        for menu, show in self._menus.values():
            vb.visible_if(show, lambda menu=menu: vb.widget(menu))

    def _build_ask(self, vb) -> None:
        w = self.w

        def buttons() -> None:
            for button, show in self._ask:
                vb.visible_if(show, lambda button=button: vb.widget(button))

        vb.vstack(lambda: (vb.widget(w.ag_ask_text), vb.hstack(buttons)))

    def build_discard(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.ag_discard_text),
                vb.hstack(
                    lambda: (vb.spacer(), vb.widget(w.ag_discard_no), vb.widget(w.ag_discard_yes))
                ),
            )
        )

    def build_new(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.visible_if(w.ag_issue_show, lambda: (vb.widget(w.ag_issue), vb.widget(w.ag_task))),
                vb.form(
                    lambda: (
                        vb.visible_if(w.ag_may_continue, lambda: vb.form_row("Session", w.ag_past)),
                        vb.visible_if(w.ag_is_new, lambda: vb.form_row("Agent", w.ag_agent)),
                        vb.visible_if(w.ag_projects_show, lambda: vb.form_row("Project", w.ag_project)),
                        vb.visible_if(w.ag_machine_show, lambda: vb.form_row("Runs on", w.ag_machine)),
                        vb.visible_if(w.ag_elsewhere_show, lambda: vb.form_row("Folder there", w.ag_elsewhere)),
                        vb.visible_if(w.ag_place_show, lambda: vb.form_row("Works in", w.ag_place)),
                    )
                ),
                vb.visible_if(w.ag_place_show, lambda: vb.widget(w.ag_place_note)),
                vb.visible_if(w.ag_elsewhere_noted, lambda: vb.widget(w.ag_elsewhere_note)),
                vb.visible_if(w.ag_new_auto_show, lambda: vb.widget(w.ag_new_auto)),
                vb.visible_if(w.ag_unasked, lambda: vb.widget(w.ag_unasked_text)),
                vb.hstack(
                    lambda: (vb.spacer(), vb.widget(w.ag_cancel_new), vb.widget(w.ag_start, focus_on_open=True))
                ),
            )
        )

    def _event_from_thread(self, session_id: int, event: object) -> None:
        self.w._post(lambda: self._event(session_id, event))

    def _past_from_thread(self, session_id: int, event: object) -> None:
        self.w._post(lambda: self._told(session_id, event))

    def _view(self, session_id: int) -> SessionView | None:
        view = self._views.get(session_id)
        if view is None and session_id not in self._closed:
            try:
                running = self.sessions.get(session_id)
            except KeyError:
                return None
            branch = running.worktree.branch if running.worktree is not None else ""
            elsewhere = running.root is not None and running.root != pathlib.Path(self.w.core.workspace.root).resolve()
            view = SessionView(
                session_id, running.spec.title, running.place, branch,
                doing=running.task, project=running.root.name if elsewhere else "",
                machine=running.machine.host if running.machine is not None else "",
            )
            self._views[session_id] = view
            self._show_choices()
        return view

    def _told(self, session_id: int, event: object, now: float | None = None) -> SessionView | None:
        view = self._view(session_id)
        if view is None:
            return None
        view.apply(event, now)
        if isinstance(event, Quota):
            self._quotas[view.title] = event
        elif isinstance(event, Led):
            self._put_under_leader(view)
        self._select_if_none(session_id)
        self._render_soon(session_id)
        return view

    def _event(self, session_id: int, event: object) -> None:
        view = self._told(session_id, event, time.time())
        if view is None:
            return
        view.activity.timed(event, time.monotonic())
        if isinstance(event, (TurnEnded, SessionEnded)):
            self.w._review.turn_ended(session_id)
            self._pictures.files_changed()
            view.unread = session_id != self._current and not (isinstance(event, TurnEnded) and event.stop_reason == "cancelled")
            if session_id == self._current and not (isinstance(event, TurnEnded) and event.went_well):
                self._take_back()
        elif isinstance(event, ApprovalAsk) or (isinstance(event, PermissionAsk) and not event.auto):
            self.w._reveal_panel("agents")
        elif isinstance(event, Answered) and view.pending:
            self._settled_at = time.monotonic() + _SETTLE_SECONDS  # the next question takes the buttons' place

    def _render_soon(self, session_id: int) -> None:
        """After the events already waiting: drawing the whole chat for each of a replay's
        hundreds would hold the window for seconds."""
        if session_id in self._to_render:
            return
        self._to_render.add(session_id)

        def render() -> None:
            self._to_render.discard(session_id)
            self._rendered_if_current(session_id)

        self.w._post(render)

    def is_busy(self, session_id: int) -> bool:
        """True from a prompt until the agent's turn ends."""
        view = self._views.get(session_id)
        return view is not None and view.busy

    def _select_if_none(self, session_id: int) -> None:
        if self._current is None:
            self._select(session_id)

    def _rendered_if_current(self, session_id: int) -> None:
        self._show_choices()  # its tab says what it does
        if session_id == self._current:
            self._render()
        else:
            self.w._timeline.changed()  # one of its sub-agents, maybe

    def _current_view(self) -> SessionView | None:
        return self._views.get(self._current) if self._current is not None else None

    def current_view(self) -> SessionView | None:
        """The session shown."""
        return self._current_view()

    def sub_agents(self, view: SessionView) -> list[SessionView]:
        """Those it started, and those they started."""
        return [each for each in self._views.values() if self._led_by(each.id, view.id)]

    def read_commits(self, view: SessionView, then) -> None:
        """What it committed on its branch since its base, on a worker; `then(commits)` on the window's thread.

        simplify: an agent without a worktree has none, though it may commit in the project: which of the project's
        commits are its own is not known."""
        try:
            running = self.sessions.get(view.id)
        except KeyError:
            return then([])
        if running.worktree is None:
            return then([])
        root = running.root or self.w.core.workspace.root
        self._submit(worktree.commits, root, running.worktree, then=then, failed=lambda _error: then([]), worker=self._opener)

    def _put_under_leader(self, view: SessionView) -> None:
        """Its tab after those of its leader and of the leader's other sub-agents; the user may move it then."""
        ids = [each for each in self._views if each != view.id]
        if view.leader not in ids:
            return
        at = ids.index(view.leader) + 1
        while at < len(ids) and self._led_by(ids[at], view.leader):
            at += 1
        ids.insert(at, view.id)
        self._views = {each: self._views[each] for each in ids + [view.id] if each in self._views}
        self._show_choices()

    def _led_by(self, id: int, leader: int | None) -> bool:
        """Started by `leader`, or by one of its sub-agents."""
        seen = set()
        while (view := self._views.get(id)) is not None and view.leader is not None and id not in seen:
            if view.leader == leader:
                return True
            seen.add(id)
            id = view.leader
        return False

    def _tab_items(self) -> dict[str, int]:
        """The tabs' items, in their order: the sessions' ids, or with a PRISM whose tabs take no title, their titles."""
        return {(str(view.id) if self._keyed else self._title(view)): view.id for view in self._views.values()}

    def _title(self, view: SessionView) -> str:
        """With the agents it leads or answers to. What each session does is a dot before it (`_tab_tones`); with a
        PRISM without, words after it."""
        leads = sum(1 for each in self._views.values() if each.leader == view.id)
        named = view.label + lead_note(view, leads) + self._progress_note(view)
        if self._marked:
            return named
        # simplify: words in the title with a PRISM without tab marks (0.1.18 and before); drop them once the least
        # PRISM Candide takes has `tabs.marks`.
        return named + tab_mark(view.activity, bool(view.pending), view.unread and view.id != self._current)

    def _progress_note(self, view: SessionView) -> str:
        """Its plan's steps and its sub-agents'; the minutes only where a title changes without the page built again."""
        subs = [each.progress for each in self._views.values() if self._led_by(each.id, view.id)]
        line = progress_line(view.progress, subs, time.time() if self._keyed else None)
        return f" · {line}" if line else ""

    def _title_of_item(self, item: str) -> str:
        view = self._views.get(int(item)) if item.isdecimal() else None
        return self._title(view) if view is not None else item

    def shown_titles(self) -> list[str]:
        """The tabs' titles as the user reads them, in their order."""
        return [self._title_of_item(item) if self._keyed else item for item in self.w.ag_tabs.to_list()]

    def _tab_tones(self) -> dict[str, str]:
        """By title, as marks are: working, asks, failed, ended, or an answer not read yet on a tab not shown."""
        tones = {}
        for view in self._views.values():
            if tone := tab_tone(view.activity, bool(view.pending), view.unread and view.id != self._current):
                tones[self._title(view)] = tone
        return tones

    def _retitle(self) -> None:
        """A tab whose title changed shows it, its item and its page kept."""
        tabs = self.w.ag_tabs
        for index, item in enumerate(tabs.to_list()):
            id = int(item)
            if self._titled.get(id) != (title := self._title(self._views[id])):
                self._titled[id] = title
                tabs.set(index, item)

    @property
    def _marked(self) -> bool:
        return hasattr(self.w.ag_shown, "marks")

    def _show_choices(self) -> None:
        if (shown := self._current_view()) is not None:
            shown.unread = False
        titles = self._tab_items()
        w = self.w
        self._showing = True
        try:
            if w.ag_tabs.to_list() != list(titles):  # without `title=`, each change builds the page again
                w.ag_tabs.replace_all(list(titles))
            if self._keyed:
                self._retitle()
            if self._marked and w.ag_shown.marks != (tones := self._tab_tones()):
                w.ag_shown.marks = tones
            self._tabbed = set(titles.values())
            ids = list(titles.values())
            if self._current in ids and w.ag_shown.value != ids.index(self._current):
                w.ag_shown.value = ids.index(self._current)
        finally:
            self._showing = False
        w.ag_none.value = not titles

    def _select(self, session_id: int | None) -> None:
        self._current = session_id
        self._show_choices()
        self._render()

    def _tab_picked(self, index: int) -> None:
        ids = self._ids_in_tabs()
        if self._showing or not 0 <= index < len(ids) or ids[index] == self._current:
            return
        self._select(ids[index])

    def go_to_tab(self, index: int) -> None:
        """Shown with its panel, ready to write to."""
        if index >= self.tab_count():  # closed since the menu was made
            return
        self.w._reveal_panel("agents")
        self.w.ag_shown.value = index
        self.w.ag_prompt.focus()

    def tab_count(self) -> int:
        return len(self._ids_in_tabs())

    def _ids_in_tabs(self) -> list[int]:
        """By the number each item is or begins with: a title may change between a click and its event."""
        return [int(number) for title in self.w.ag_tabs.to_list() if (number := title.partition(":")[0]).isdecimal()]

    def _tabs_changed(self) -> None:
        """A tab dragged takes its session along; one closed closes it, after a question when its agent works."""
        if self._showing:
            return
        ids = self._ids_in_tabs()
        closed = [self._views[each] for each in self._tabbed - set(ids) if each in self._views]
        self._views = {each: self._views[each] for each in [*ids, *self._views] if each in self._views}
        for view in closed:
            if view.busy:
                self._ask_close(view)
            else:
                self._close(view)
        if closed or [*self._views] != ids:
            self._show_choices()

    def _ask_close(self, view: SessionView) -> None:
        """Its tab comes back until the user says yes."""
        self._confirm(f"{view.label} is still working. Stop it and close its tab?", "Close", lambda: view.id in self._views and self._close(view))

    def _render(self) -> None:
        w = self.w
        view = self._current_view()
        w.ag_header.value = header_text(view)
        w._timeline.changed()
        self._draw_chat(view)
        self._show_pending(view.pending[0] if view and view.pending else None)
        busy = view is not None and view.busy
        w.ag_busy.value = busy
        self._show_activity(view)
        w.ag_next.value = waiting_text(self.sessions.waiting(view.id)) if view else ""
        w.ag_next_show.value = bool(w.ag_next.value)
        self._show_auto(view)
        self._show_options(view.options if view else ())
        w.ag_usage.value = self._status(view) if view else ""
        w.ag_usage_show.value = bool(w.ag_usage.value)

    def _show_activity(self, view: SessionView | None) -> None:
        w = self.w
        w.ag_activity.value = status_line(view.activity, bool(view.pending), time.monotonic()) if view else ""
        w.ag_activity_show.value = bool(w.ag_activity.value)
        if view is not None and view.activity.began is not None and self._ticking is None and not self._stopped:
            self._ticking = threading.Timer(1.0, lambda: self.w._post(self._ticked))  # the seconds it works go on
            self._ticking.daemon = True
            self._ticking.start()

    def _ticked(self) -> None:
        self._ticking = None
        self._show_activity(self._current_view())
        if self._keyed:
            self._retitle()  # simplify: the minutes in the titles go on only while the shown agent works

    def set_light(self, light: bool) -> None:
        if self.sessions is not None:  # without agents, nothing is shown
            self._pictures.set_light(light)

    def _folder_of(self, view: SessionView) -> pathlib.Path:
        """Where its agent works."""
        running = self.sessions.get(view.id)
        return running.worktree.path if running.worktree is not None else running.root or self.w.core.workspace.root

    def _status(self, view: SessionView) -> str:
        lines = [options_text(view.options), usage_text(view.usage, self._quota(view), time.time())]
        return "\n".join(line for line in lines if line)

    def _quota(self, view: SessionView) -> Quota | None:
        """The account's limits: the last ones any session of the same agent told."""
        return self._quotas.get(view.title)

    def _show_options(self, options: tuple[Option, ...]) -> None:
        for name, (items, sets) in menus_of(options).items():
            menu, show = self._menus[name]
            self._menu_sets[name] = sets
            if items != self._menu_items[name]:  # setting them again would close an open menu
                self._menu_items[name] = items
                menu.items = items
            show.value = bool(items)

    def _option_chosen(self, menu: str, label: str) -> None:
        view = self._current_view()
        if view is None:
            return
        chosen = self._menu_sets[menu].get(label)
        self._menu_items[menu] = []  # PRISM flipped the tick: show the agent's until it answers
        self._show_options(view.options)
        if chosen is None:
            return
        if isinstance(chosen, Option):
            self._search_values(view, chosen)
        else:
            self._set_option(view, *chosen)

    def _search_values(self, view: SessionView, option: Option) -> None:
        names = value_names(option)
        self.w._choose(list(names), lambda name: self._set_option(view, option.id, names[name]))

    def _set_option(self, view: SessionView, option_id: str, value: str | bool) -> None:
        session = self.sessions.get(view.id).session
        if session is not None:
            session.set_option(option_id, value)

    def _commands(self) -> tuple[Command, ...]:
        view = self._current_view()
        return view.commands if view is not None else ()

    def _show_pending(self, pending: Pending | None) -> None:
        w = self.w
        w.ag_ask_has.value = pending is not None
        w.ag_ask_text.value = pending.text if pending is not None else ""
        names = pending.names if pending is not None else ()
        if len(names) > _ASK_BUTTONS:
            names = (*names[: _ASK_BUTTONS - 1], _MORE_ANSWERS)
        for index, (button, show) in enumerate(self._ask):
            name = names[index] if index < len(names) else None
            button.text = name or ""
            show.value = name is not None

    def _ask_clicked(self, index: int, clicks: int) -> None:
        """Changing a button's text notifies its observers too: only a new click counts."""
        if clicks == self._ask_clicks[index]:
            return
        self._ask_clicks[index] = clicks
        view = self._current_view()
        names = view.pending[0].names if view is not None and view.pending else ()
        if len(names) > _ASK_BUTTONS and index == _ASK_BUTTONS - 1:
            asked = view.id, view.pending[0].key
            self.w._quick.choose(
                [(name, functools.partial(self._answer, asked, at)) for at, name in enumerate(distinct(list(names)))]
            )
        else:
            self._answer_pending(index)

    def _answer(self, asked, index: int) -> None:
        """From the list, which stayed open a while: only for the session and the question it was opened
        on (two agents may name their questions alike)."""
        view = self._current_view()
        if view is not None and view.pending and (view.id, view.pending[0].key) == asked:
            self._answer_pending(index)

    def _answer_pending(self, index: int) -> None:
        view = self._current_view()
        if view is None or not view.pending or time.monotonic() < self._settled_at:
            return
        key = view.pending[0].key
        if key in view.asks:
            self._choose_option(view, key, index)
        else:
            self.sessions.decide(view.id, view.approvals[key].id, index == 0)

    def _show_auto(self, view: SessionView | None) -> None:
        running = self.sessions.get(view.id) if view is not None else None
        on = running is not None and running.session is not None and running.session.auto
        self._showing = True
        try:
            self.w.ag_auto.value = on
        finally:
            self._showing = False

    def link_clicked(self, target: str) -> None:
        """A link in the chat: a tool call's diff or output, or a thought of the shown session, else a web address or a file
        of the project, wherever the agent's own words point."""
        view = self._current_view()
        if view is None:
            return
        key = target.removeprefix(_DIFF_LINK)
        thought = target.removeprefix(THINKING_LINK)
        if target.startswith(_DIFF_LINK) and key in view.diffs:
            self._open_diff(key, view.diffs[key])
        elif target.startswith(THINKING_LINK) and thought.isdecimal():
            view.transcript.toggle_thought(int(thought))
            self._render()
        elif target.startswith(OUTPUT_LINK) and target.removeprefix(OUTPUT_LINK) in view.diffs:  # a tool call of its own
            view.transcript.toggle_output(target.removeprefix(OUTPUT_LINK))
            self._render()
        else:
            self.w._follow_in_page("", target)

    def _choose_option(self, view: SessionView, key: str, index: int) -> None:
        ask = view.asks[key]
        option_id, _name, _kind = ask.options[index]
        self.sessions.choose(view.id, ask.id, option_id)

    def _open_diff(self, call_id: str, diffs: tuple[Diff, ...]) -> None:
        if not diffs:
            return
        done: concurrent.futures.Future = concurrent.futures.Future()
        done.set_result(diff_text(diffs))
        self.w._git._show_diff(f"diff:agent:{diffs[0].path}", done)

    def _plus(self) -> None:
        self._open_new_popup(None)

    def start_for(self, task: Task, place: str = "worktree", may_continue: bool = False) -> None:
        """Asks which agent takes `task`, a new one or one that runs, then gives it the task's prompt as the user left it.
        `may_continue`: the conversation shown may well have made the change, so it is proposed."""
        self._open_new_popup(task)
        self._offer_running(task, place, may_continue)
        self.w.ag_new_auto.value = False  # strangers write issues and logs: the user looks at each command
        if place == "folder":  # the task is about what this window shows, which a worktree has not
            self.w.ag_place.options = [THIS_FOLDER]
        if _name_of(place) in self.w.ag_place.options:
            self.w.ag_place.value = _name_of(place)
        self._show_new_rows()

    def _offer_running(self, task: Task, place: str, may_continue: bool) -> None:
        w, root = self.w, pathlib.Path(self.w.core.workspace.root).resolve()
        labels = {view.id: view.label for view in self._views.values()}
        here = conversations(
            [(labels[each.id], each) for each in self.sessions.running() if each.id in labels], task, place, root
        )
        self._takers = {**here, **terminals(w._herdr.agents(), task, root)}
        w.ag_agent.options = [*here, *self._agent_names, *(label for label in self._takers if label not in here)]
        shown_one = next((label for label, session_id in here.items() if session_id == self._current), None)
        w.ag_agent.value = shown_one if may_continue and shown_one else next(iter(self._agent_names), None)
        self._show_new_rows()

    def _open_new_popup(self, task: Task | None) -> None:
        w = self.w
        self._task, self._takers = task, {}
        self._fill_new_popup()
        w.ag_task.value = task.prompt if task else ""
        w.ag_issue.value = task.title if task else ""
        w.ag_issue_show.value = task is not None
        w.ag_may_continue.value = task is None
        w.ag_popup.open = True

    def _fill_new_popup(self) -> None:
        w = self.w
        specs = load_agents()
        self._agent_names = {spec.title: spec.name for spec in specs}
        w.ag_agent.options = list(self._agent_names)
        if w.ag_agent.value is None and self._agent_names:
            w.ag_agent.value = next(iter(self._agent_names))
        self._past = {past_label(past): past for past in reversed(self.sessions.past())}
        w.ag_past.options = [NEW_SESSION, *reversed(self._past)]
        w.ag_past.value = NEW_SESSION
        own, *others = self.sessions.projects()
        self._projects = {shown(own): None, **{shown(path): path for path in others}}
        w.ag_project.options = list(self._projects)
        w.ag_project.value = shown(own)
        w.ag_machine.options = [THIS_COMPUTER, *KnownPlaces().of(own), _ANOTHER]
        w.ag_machine.value = THIS_COMPUTER
        w.ag_elsewhere_note.value = _ELSEWHERE_NOTE
        self._project_chosen(shown(own))
        self._past_chosen(NEW_SESSION)

    def _start_clicked(self) -> None:
        w = self.w
        agent = self._agent_names.get(w.ag_agent.value)
        past = self._past.get(w.ag_past.value)
        try:
            elsewhere = self._elsewhere()
        except ValueError as error:
            self._note_elsewhere(str(error))
            return
        w.ag_popup.open = False
        if self._task is not None:
            self._task = replace(self._task, prompt=w.ag_task.value)
        taker = self._takers.get(w.ag_agent.value) if self._task is not None else None
        if taker is not None:
            self._give_to(taker, self._task)
            return
        if self._task is not None and agent is not None:
            self.starting.append(self._task)
        if past is not None:
            self._open_session(self.sessions.resume, past, w.ag_new_auto.value, then=self._resumed)
            return
        if agent is None:
            w.status.value = "Choose an agent first"
            return
        if elsewhere:
            w.status.value = f"Preparing {elsewhere}\u2026"
        self._open_session(
            self._open_for,
            self._task,
            agent,
            "worktree" if elsewhere else _PLACES[w.ag_place.value],
            w.ag_new_auto.value,
            project=self._projects.get(w.ag_project.value) if self._task is None else None,
            elsewhere=elsewhere,
            then=self._opened_elsewhere if elsewhere else self._opened,
            failed=self._refused_elsewhere if elsewhere else None,
        )

    def _open_session(self, call, *args, then, **more) -> None:
        self._opening += 1
        if self._task is None:
            self.w.ag_prompt.focus()
        self._submit(self._opening_ends, call, *args, then=then, worker=self._opener, **more)

    def _opening_ends(self, call, *args, **more) -> int:  # on the opener's thread
        try:
            return call(*args, **more)
        finally:
            self.w._post(lambda: setattr(self, "_opening", self._opening - 1))

    def _not_started(self) -> None:
        self._sent_early = False
        self.w.ag_popup.open = False

    def _elsewhere(self) -> str:
        """The clone on another machine to work in, "" for this computer; ValueError when it is not one."""
        w = self.w
        if not w.ag_machine_show.value or w.ag_machine.value in (None, THIS_COMPUTER):
            return ""
        place = w.ag_elsewhere.value if w.ag_machine.value == _ANOTHER else w.ag_machine.value
        return ":".join(remote.parse(place))

    def _note_elsewhere(self, why: str) -> None:
        self.w.ag_elsewhere_note.value = why
        self._show_new_rows()

    def _opened_elsewhere(self, session_id: int) -> None:
        self.w.status.value = ""
        self._opened(session_id)

    def _refused_elsewhere(self, error: Exception) -> None:
        """The form again, as it was filled in, with the reason; unless the user went on to something else."""
        self.w.status.value = f"agents: {error}"
        if not self.w.ag_popup.open:
            self._note_elsewhere(str(error))
            self.w.ag_popup.open = True

    def _give_to(self, taker: int | Terminal, task: Task) -> None:
        if isinstance(taker, int):
            self._go_on(taker, task)
            return
        if not task.prompt.strip():
            self._ask_again(task, "Write what it has to do")
            return
        root = pathlib.Path(self.w.core.workspace.root).resolve()
        self.w._herdr.give(taker, told_elsewhere(task.prompt, taker, root), refused=lambda: self._ask_again(task))

    def _ask_again(self, task: Task, why: str = "") -> None:
        """With what was written, unless the user went on to something else."""
        if why:
            self.w.status.value = why
        if self._task is task:
            self.w.ag_popup.open = True

    def _go_on(self, session_id: int, task: Task) -> None:
        if session_id not in self._closed:
            # As the popup says, whatever it was before: the task quotes what a program or a stranger wrote.
            self.sessions.set_auto(session_id, bool(self.w.ag_new_auto.value))
            running = self.sessions.get(session_id)
            running.purpose = running.purpose or task
        if session_id in self._closed or not self.sessions.submit(session_id, Waiting(task.prompt)):
            self.w.status.value = "That conversation has ended: ask again, and choose an agent"
            return
        self._select(session_id)
        self.w._reveal_panel("agents")

    def _open_for(self, task: Task | None, *args, **more) -> int:
        """On a worker: the agent has its task even if the window closes meanwhile."""
        try:
            session_id = self.sessions.open(*args, **more)
            if elsewhere := more.get("elsewhere"):
                KnownPlaces().used(pathlib.Path(self.w.core.workspace.root), elsewhere)
            if task is not None:
                self.sessions.get(session_id).purpose = task
                if task.prompt.strip():
                    self.sessions.submit(session_id, Waiting(task.prompt))
            return session_id
        finally:
            if task is not None:
                self.starting.remove(task)

    def _resumed(self, session_id: int) -> None:
        self._opened(session_id)
        self.start()  # its worktree is no longer a leftover

    def _opened(self, session_id: int) -> None:
        self._view(session_id)
        self._select(session_id)
        if self._sent_early:
            self._sent_early = False
            self.submit(self.w.ag_prompt.value)

    def _prompt_entered(self, text: str) -> None:
        if self._completion.accept():
            return
        if self._current_view() is None and (text.strip() or self._attachments.attached):
            self._ask_who(text)
        else:
            self.submit(text)

    def _ask_who(self, text: str) -> None:
        """Nobody to send it to: it stays in the prompt, for the session that starts or that the user starts now."""
        self._sent_early = True
        if self._opening:
            self.w.status.value = "It is sent when the agent has started"
        else:
            self._open_new_popup(None)

    def submit(self, text: str) -> None:
        view = self._current_view()
        text = text.strip()
        if view is None or not (text or self._attachments.attached):
            return
        if self._attachments.reading:
            self.w.status.value = "A picture is still being read: send it again in a moment"
            return
        attached = self._attachments.take()
        message = Waiting(text, self._with(self._files_for(text), paths_of(attached)), images_of(attached), attached)
        if self.sessions.submit(view.id, message):
            self.w.ag_prompt.value = ""
        else:
            self._attachments.restore(message.attached)
        self._rendered_if_current(view.id)

    def _take_back(self) -> None:
        """The last message waiting returns to the prompt."""
        view = self._current_view()
        if view is None or not self.sessions.waiting(view.id):
            return
        if self.w.ag_prompt.value.strip():
            self.w.status.value = "Send or clear what the prompt holds first"
            return
        message = self.sessions.take_back(view.id)
        if message is not None:
            self._attachments.restore(message.attached)
            self.w.ag_prompt.value = message.text
        self._rendered_if_current(view.id)

    @property
    def takes_drops(self) -> bool:
        """Whether a conversation shows, for a picture to go to."""
        return self._current_view() is not None

    def _with(self, files: list[tuple[pathlib.Path, str]], attached: list[tuple[pathlib.Path, str]]) -> list[tuple[pathlib.Path, str]]:
        """The files of the prompt, and those attached that it does not name already."""
        root = pathlib.Path(self.w.core.workspace.root)
        named = {path if path.is_absolute() else root / path for path, _selection in files}
        return files + [(path, selection) for path, selection in attached if path not in named]

    def dropped_on_prompt(self, paths: list[str]) -> bool:
        """Whether the prompt took this drop already."""
        return self._attachments.took_drop(paths)

    def attach(self, paths: list[pathlib.Path]) -> None:
        """Files for the next prompt: a picture goes as one, another file as its path."""
        self._attachments.add_files(paths)

    def _image_refusal(self) -> str:
        view = self._current_view()
        session = self.sessions.get(view.id).session if view is not None else None
        return "This agent takes no pictures" if session is not None and session.takes_images is False else ""

    def _files_for(self, text: str) -> list[tuple[pathlib.Path, str]]:
        """The open file with its selection, and the files the prompt names with an @."""
        active = self._active_file()
        named = mentioned(text, self.w.core.workspace.files()) if "@" in text else []
        shown = {path.as_posix() for path, _selection in active}
        return active + [(pathlib.Path(path), "") for path in named if path not in shown]

    def _draw_chat(self, view: SessionView | None) -> None:
        """The chat drawn again only when it changed. With PRISM 0.1.18, not while the user selects in it: drawing
        replaces the whole text, which takes the selection away. Held, it is drawn once the selection is gone."""
        w = self.w
        shown = (view.id if view else None, view.transcript.markdown(chat_tones(w.core.settings.current)) if view else "")
        if shown == self._drawn:
            return
        if shown[0] == self._drawn[0] and self._selecting():
            if not self._held:
                self._held = True
                held = threading.Timer(_HOLD_SECONDS, lambda: w._post(self._draw_held))
                held.daemon = True
                held.start()
            return
        self._drawn = shown
        w.ag_transcript.set_text(shown[1], markdown=prism.has_markdown)
        self._pictures.drawn(self._folder_of(view) if view else None)

    def _draw_held(self) -> None:
        self._held = False
        self._draw_chat(self._current_view())

    def _selecting(self) -> bool:
        """Whether drawing waits: never with a PRISM whose set_text keeps the selection (observe_selection came with it).

        simplify: the hold is for PRISM 0.1.18 and before; drop it with them."""
        document = self.w.ag_transcript
        return not hasattr(document, "observe_selection") and document.selection[0] != document.selection[1]

    def _active_file(self) -> list[tuple[pathlib.Path, str]]:
        w = self.w
        path = w.current_path
        document = w._documents.get(path) if path is not None else None
        if document is None or path in w._library:
            return []
        return [(pathlib.Path(path), selected_text(document.text, document.selection))]

    def _cancel_turn(self) -> None:
        view = self._current_view()
        if view is not None:
            self.sessions.cancel(view.id)

    def _auto_changed(self, on: bool) -> None:
        view = self._current_view()
        if self._showing or view is None:
            return
        self.sessions.set_auto(view.id, bool(on))

    def _more_chosen(self, label: str) -> None:
        view = self._current_view()
        if view is None:
            return
        if label == "Close":
            self._close(view)
        elif label == "Timeline":
            self.w._timeline.show()
        elif label == "Review":
            self.w._review.start(view.id)
        elif label == "Pull request…":
            self._pull_request(view)
        elif label == "Continue":
            self._submit(self.sessions.again, view.id, then=lambda session_id: self._continued(view, session_id), worker=self._opener)
        elif label == "Discard" and view.branch:
            self.ask_discard(view.id)
        elif label in _SESSION_CALLS:
            self._run_session_call(view, label)

    def _continued(self, before: SessionView, session_id: int) -> None:
        if before.id in self._views:
            self._close(before)
        self._opened(session_id)

    def _pull_request(self, view: SessionView) -> None:
        """The pull request form for a worktree session's branch; what the agent left uncommitted is
        committed under the title when the form is sent."""
        wt = self.sessions.get(view.id).worktree
        if wt is None:
            self.w.status.value = "Only a worktree session has a branch for a pull request"
            return
        if view.busy:
            self.w.status.value = "The agent is still working"
            return
        github = GitHub(wt.path)

        def read() -> worktree.Unpublished:
            remote.bring(self.sessions.get(view.id).root, wt)
            return worktree.unpublished(wt, github.remotes_of(github.target("")))

        self.w.status.value = "Reading what it would publish…"
        self._submit(read, then=lambda shown: self._pull_request_of(view, wt, shown, read))

    def _pull_request_of(self, view: SessionView, wt, shown: worktree.Unpublished, read) -> None:
        """The form shows what gets published: the agent may have left files nobody asked for."""
        if not shown.files:
            self.w.status.value = "There is nothing to publish"
            return
        self.w.status.value = ""

        def commit(title: str) -> tuple[bool, str]:
            if view.busy or read() != shown:
                return False, "The files changed since the form was opened: open it again"
            return worktree.commit_all(wt, title)

        task = self.sessions.get(view.id).purpose
        self.w._git.new_pull_request(
            GitHub(wt.path),
            title=task.pr_title if task else "",
            body=task.pr_body if task else "",
            before=commit,
            files=published_text(shown.files),
        )

    def ask_discard(self, session_id: int) -> None:
        """Asks before discarding a worktree session; its review ends when the user confirms."""
        view = self._view(session_id)
        if view is None or not view.branch:
            return

        def discard() -> None:
            self.w._review.end(session_id)
            self._run_session_call(view, "Discard")

        self._ask_discard(view.branch, discard)

    def ask_discard_leftover(self, wt) -> None:
        def discard() -> None:
            self.w._review.end(wt.name)
            self._leftover(self.sessions.discard_leftover, wt)

        self._ask_discard(wt.branch, discard)

    def _ask_discard(self, branch: str, discard: Callable[[], None]) -> None:
        self._confirm(f"Discard {branch}? The work in it is deleted.", "Discard", discard)

    def _confirm(self, question: str, yes: str, act: Callable[[], object]) -> None:
        self._discarding = act
        self.w.ag_discard_text.value = question
        self.w.ag_discard_yes.text = yes
        self.w.ag_discard_popup.open = True

    def _discard_confirmed(self) -> None:
        self.w.ag_discard_popup.open = False
        discard, self._discarding = self._discarding, _nothing
        discard()

    def _run_session_call(self, view: SessionView, label: str) -> None:
        call = getattr(self.sessions, _SESSION_CALLS[label])
        self._submit(call, view.id, then=lambda result: self._reported(view.id, result))

    def _reported(self, session_id: int, result) -> None:
        if isinstance(result, tuple):
            message = merge_message(result[1], self.w._review.reviewing(session_id))
            self.sessions.note(session_id, message)
        self.start()

    def _close(self, view: SessionView) -> None:
        self.w._review.end(view.id)
        self._submit(self.sessions.forget, view.id, then=lambda _result: self.start())
        self._closed.add(view.id)
        del self._views[view.id]
        self._select(next(iter(self._views), None))

    def read_unsaved(self, target: pathlib.Path) -> str | None:
        """On an agent's thread: the text of an open file with unsaved edits, else None. The
        documents are the logic thread's, so it reads the text and this waits for it; the agent
        reads the file from disk when that takes too long."""
        return self._of_unsaved(target, self._unsaved_text, late=None)

    def write_unsaved(self, target: pathlib.Path, text: str, seen: str | None) -> bool | None:
        """On an agent's thread: writes an open file with unsaved edits, in the editor and on disk.
        False when the edits are not in `seen`, what the agent read, or when the window does not
        answer; None for any other file."""
        return self._of_unsaved(target, lambda name: self._replace_unsaved(name, text, seen), late=False)

    def _of_unsaved(self, target: pathlib.Path, call: Callable[[str], object], late: object):
        """`call(name)`'s answer from the logic thread, None for a file without unsaved edits, `late`
        when it takes too long: the call is then not made any more."""
        w = self.w
        try:
            name = pathlib.Path(target).relative_to(w.core.workspace.root.resolve()).as_posix()
        except ValueError:
            return None
        if name not in w._modified:
            return None
        answer: concurrent.futures.Future = concurrent.futures.Future()
        if not w._post(lambda: _answer(answer, call, name), owed=True):
            return None
        try:
            return answer.result(_READ_SECONDS)
        except concurrent.futures.TimeoutError:
            return late if answer.cancel() else answer.result()

    def _replace_unsaved(self, name: str, text: str, seen: str | None) -> bool | None:
        current = self._unsaved_text(name)
        if current is None:
            return None
        if current != seen:
            return False
        self.w.replace_and_save(name, text)
        return True

    def _unsaved_text(self, name: str) -> str | None:
        document = self.w._documents.get(name)
        return document.text if document is not None and name in self.w._modified else None

    def _read_leftovers(self) -> list:
        try:
            return self.sessions.leftovers()
        except Exception:
            _LOGGER.exception("cannot list the leftover worktrees")
            return []

    def _build_leftovers(self, vb) -> None:
        """One line above the chat, as high as a button: a list there took the room of the chat."""
        w = self.w
        vb.hstack(
            lambda: (
                vb.widget(w.ag_left_text),
                vb.visible_if(w.ag_left_many, lambda: vb.widget(w.ag_left_pick)),
                vb.spacer(),
                vb.widget(w.ag_left_merge),
                vb.widget(w.ag_left_discard),
                vb.widget(w.ag_left_review),
            )
        )

    def _wire_leftovers(self) -> None:
        w = self.w
        w.ag_left_merge.observe(lambda _clicks: self._on_leftover(lambda wt: self._leftover(self.sessions.merge_leftover, wt)))
        w.ag_left_discard.observe(lambda _clicks: self._on_leftover(self.ask_discard_leftover))
        w.ag_left_review.observe(lambda _clicks: self._on_leftover(w._review.start))
        if prism_has("live_tooltips"):  # with PRISM 0.1.18, each says what it does without naming the branch
            for button, said in ((w.ag_left_merge, "Merge {} into your branch"), (w.ag_left_discard, "Delete {} and its worktree"), (w.ag_left_review, "Review the changes of {}")):
                w.set_tooltip(button, lambda said=said: self.leftover_tip(said))

    def leftover_tip(self, said: str) -> str | None:
        wt = self.leftover_shown()
        return said.format(wt.branch) if wt is not None else None

    def _show_leftovers(self, worktrees: list) -> None:
        w = self.w
        self._leftovers = worktrees
        w.ag_has_left.value = bool(worktrees)
        w.ag_left_many.value = len(worktrees) > 1
        branches = [wt.branch for wt in worktrees]
        w.ag_left_pick.options = branches
        if w.ag_left_pick.value not in branches:
            w.ag_left_pick.value = branches[0] if branches else None
        # The worktrees of agents that ended; the buttons' tooltips say what they do with them.
        w.ag_left_text.value = f"Leftover: {branches[0]}" if len(worktrees) == 1 else f"Leftovers ({len(worktrees)})"

    def leftover_shown(self):
        """The leftover worktree the buttons act on: the only one, or the one chosen."""
        chosen = self.w.ag_left_pick.value
        return next((wt for wt in self._leftovers if wt.branch == chosen), None)

    def _on_leftover(self, act: Callable) -> None:
        if (wt := self.leftover_shown()) is not None:
            act(wt)

    def _leftover(self, act, wt) -> None:
        def run():
            try:
                return act(wt)
            except ValueError as error:
                return False, str(error)

        self._submit(run, then=lambda result: self._leftover_done(wt.name, result))

    def _leftover_done(self, name: str, result: tuple[bool, str]) -> None:
        self.w.status.value = merge_message(result[1], self.w._review.reviewing(name))
        self.start()

    def stop(self) -> None:
        self._unobserve()
        self._stopped = True
        if self.sessions is not None:
            self.sessions.disconnect()
            self._pictures.stop()
        if self._ticking is not None:
            self._ticking.cancel()
        self._opener.shutdown(wait=False, cancel_futures=True)

    def _submit(self, call, *args, then, failed=None, worker=None, **more) -> None:
        w = self.w
        future = (worker or w._runner).submit(call, *args, **more)
        future.add_done_callback(lambda done: w._post(lambda: self._done(done, then, failed)))

    def _done(self, future, then, failed) -> None:
        try:
            result = future.result()
        except Exception as error:
            if failed is not None:
                failed(error)
            else:
                self.w.status.value = f"agents: {error}"
            return
        then(result)
