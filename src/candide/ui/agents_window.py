"""The window's Agents panel: a session picker, the shown session's header, its chat (tool lines included),
the prompt, and the popup that starts a session. Events and approval questions arrive on agent
threads and are posted to the logic thread, where the window's ag_* fields are set. Starting,
stopping and merging run on the window's command worker."""

from __future__ import annotations

import concurrent.futures
import difflib
import functools
import logging
import pathlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import prism

from candide.agents import worktree
from candide.agents.history import Past
from candide.agents.issue_prompt import Task
from candide.agents.events import (
    Command,
    Commands,
    Diff,
    Notice,
    Option,
    OptionsChanged,
    PermissionAsk,
    PromptImage,
    Prompted,
    Quota,
    SessionEnded,
    ToolCall,
    TurnEnded,
    Usage,
)
from candide.core.agents import load_agents
from candide.plugins.git import inside_repository
from candide.plugins.github import GitHub
from candide.ui import panel_icons
from candide.ui.agent_completion import PromptCompletion, mentioned
from candide.ui.agent_images import PastedImages
from candide.ui.agent_status import CATEGORIES, OTHERS, Sets, menus_of, options_text, usage_text, value_names
from candide.ui.agent_transcript import THINKING_LINK, Transcript
from candide.ui.context_menus import selected_text
from candide.ui.meson_panel import Items
from candide.ui.start_window import shown

_LOGGER = logging.getLogger(__name__)
MORE = "⋯"
NEW_SESSION = "New session"
NO_SESSION = "No agent session: press + to start one"
_DIFF_LINK = "diff:"
_ASK_BUTTONS = 4
_FILES_SHOWN = 20
# simplify: four answer buttons; ACP agents offer two to four options today. More are cut
# (and logged): add a "More…" button that cycles when an agent sends more.
# What the ⋯ menu runs on the Sessions object, by item; Close and Review are the panel's own.
_SESSION_CALLS = {"Merge": "merge", "Discard": "discard", "Stop": "stop"}
_READ_SECONDS = 2.0
_SETTLE_SECONDS = 0.4  # after an answer: a click meant for the old item must not hit the next
_PLACES = ["folder", "worktree"]
_LEFTOVER_ACTIONS = ("merge", "discard", "review")
_LEFTOVER_GLYPHS = ("M", "D", "R")
_AUTO_APPROVED = "auto-approved "
_UNCOMMITTED = "uncommitted changes in:"  # Merge's refusal, worktree.merge
_KEEP_ALL_HINT = "; commit them first, or use Keep all to bring the agent's changes in beside them"


def past_label(past: Past) -> str:
    when = time.strftime("%d %b %H:%M", time.localtime(past.when))
    return f"{past.title}  ({past.worktree or past.agent}, {when})"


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
    def one(diff: Diff) -> list[str]:
        old = diff.old.splitlines(keepends=True) if diff.old is not None else []
        before = f"a/{diff.path}" if diff.old is not None else "/dev/null"
        return list(
            difflib.unified_diff(
                old, diff.new.splitlines(keepends=True), before, f"b/{diff.path}"
            )
        )

    return "".join("".join(one(diff)) for diff in diffs)


def header_text(view: SessionView | None) -> str:
    if view is None:
        return NO_SESSION
    where = f"worktree {view.branch}" if view.branch else view.place
    if view.project:
        where += f" of {view.project}"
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
    command: str = ""


@dataclass(frozen=True)
class Waiting:
    """A message written while the agent worked: it goes when the turn ends."""

    text: str
    files: list[tuple[pathlib.Path, str]]
    images: list[PromptImage]
    pasted: list[PromptImage]  # every picture of the prompt, for its tags to hold when it is taken back


def waiting_text(waiting: list[Waiting]) -> str:
    more = f"  (+{len(waiting) - 1})" if len(waiting) > 1 else ""
    return f"Next: {waiting[0].text.partition(chr(10))[0]}{more}" if waiting else ""


@dataclass
class SessionView:
    id: int
    title: str
    place: str
    branch: str
    transcript: Transcript = field(default_factory=Transcript)
    busy: bool = False
    waiting: list[Waiting] = field(default_factory=list)
    stopped: bool = False  # by the user, in this turn: some agents end it as if they were done
    changed: set[str] = field(default_factory=set)
    asks: dict[str, PermissionAsk] = field(default_factory=dict)
    approvals: dict[str, Callable[[bool], None]] = field(default_factory=dict)
    diffs: dict[str, tuple[Diff, ...]] = field(default_factory=dict)
    pending: list[Pending] = field(default_factory=list)
    approval_count: int = 0
    options: tuple[Option, ...] = ()
    commands: tuple[Command, ...] = ()
    usage: Usage | None = None
    task: Task | None = None  # what it was started for
    doing: str = ""  # a worker's task, in a few words
    project: str = ""  # the name of the other project it works in; "" for this one

    @property
    def label(self) -> str:
        doing = f" · {self.doing}" if self.doing else ""
        return f"{self.id}: {self.title}{doing}"

    def apply(self, event: object) -> None:
        if isinstance(event, OptionsChanged):
            self.options = event.options
        elif isinstance(event, Commands):
            self.commands = event.commands
        elif isinstance(event, Usage):
            self.usage = event
        elif not isinstance(event, Quota):  # the account's: the panel keeps it
            self._chat(event)

    def _chat(self, event: object) -> None:
        self.transcript.add(event)
        if isinstance(event, Prompted):
            self.busy = True
        elif isinstance(event, ToolCall):
            self.changed |= {diff.path for diff in event.diffs}
            self.diffs[event.id] = event.diffs
        elif isinstance(event, PermissionAsk):
            self._permission(event)
        elif isinstance(event, Notice) and event.text.startswith(_AUTO_APPROVED):
            self._drop_approval(event.text.removeprefix(_AUTO_APPROVED))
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
        key = f"permission-{event.id}"
        self.asks[key] = event
        self.answered(key)
        if not event.auto:
            names = tuple(name for _id, name, _kind in event.options)
            if len(names) > _ASK_BUTTONS:
                _LOGGER.warning("%d options offered, only %d shown", len(names), _ASK_BUTTONS)
            self.pending.append(Pending(key, event.title, names, "permission"))

    def _drop_approval(self, command: str) -> None:
        for item in self.pending:
            if item.command == command:
                self.pending.remove(item)
                return

    def answered(self, key: str) -> None:
        self.pending = [item for item in self.pending if item.key != key]

    def add_approval(self, command: str, arguments: dict, answer) -> str:
        self.approval_count += 1
        key = f"approval-{self.approval_count}"
        self.approvals[key] = answer
        card = self.transcript.add_approval(key, command, arguments)
        self.pending.append(Pending(key, f"Run {card.line}", ("Allow", "Deny"), "approval", command))
        return key


class AgentsSide:
    """Held by the window, `w`: reads and sets its ag_* fields. `sessions` is `core.agents`,
    None for a folder that is not trusted: then there is no panel."""

    def __init__(self, window):
        self.w = window
        self.sessions = window.core.agents
        self._views: dict[int, SessionView] = {}
        self._quotas: dict[str, Quota] = {}  # by agent: the limits are the account's
        self._agent_names: dict[str, str] = {}
        self._past: dict[str, Past] = {}  # by label, in the new-session popup
        self._projects: dict[str, pathlib.Path | None] = {}  # by label; None for this one
        self._task: Task | None = None  # what the new-session popup is open for
        self._leftovers: list = []
        self._current: int | None = None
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
        if self.sessions is None:
            return
        window.core.panels.add("agents", "Agents", self.build_panel, area="right", icon=panel_icons.AGENTS)
        self.sessions.connect(self._event_from_thread, self._ask_from_thread, self.read_unsaved)
        self._fill_new_popup()
        self._wire()

    def _wire(self) -> None:
        w = self.w
        w.ag_session.observe(self._picked)
        w.ag_auto.observe(self._auto_changed)
        w.ag_past.observe(self._past_chosen)
        w.ag_project.observe(self._project_chosen)
        w.ag_more.on_choice(self._more_chosen)
        self._completion = PromptCompletion(w, self._commands, lambda: w._github.titles() if w._github else {})
        self._images = PastedImages(w, self._completion.insert, self._image_refusal)
        w.ag_prompt.on_submit(self._prompt_entered)
        for name, (menu, _show) in self._menus.items():
            menu.on_choice(lambda label, name=name: self._option_chosen(name, label))
        w.ag_transcript.set_link_click(self.link_clicked)
        for index, (button, _show) in enumerate(self._ask):
            button.observe(lambda clicks, index=index: self._ask_clicked(index, clicks))
        for button, act in (
            (w.ag_discard_yes, self._discard_confirmed),
            (w.ag_discard_no, lambda: setattr(w.ag_discard_popup, "open", False)),
            (w.ag_plus, self._plus),
            (w.ag_start, self._start_clicked),
            (w.ag_cancel, self._cancel_turn),
            (w.ag_next_back, self._take_back),
            (w.ag_cancel_new, lambda: setattr(w.ag_popup, "open", False)),
        ):
            button.observe(lambda _clicks, act=act: act())

    def _past_chosen(self, label: str | None) -> None:
        is_new = label not in self._past
        self.w.ag_is_new.value = is_new
        self.w.ag_projects_show.value = is_new and self._task is None and len(self._projects) > 1

    def _project_chosen(self, label: str | None) -> None:
        elsewhere = self._projects.get(label) is not None
        self.w.ag_place.options = _PLACES[1:] if elsewhere else self._places()
        self.w.ag_place.value = "worktree" if elsewhere else self.sessions.default_place()

    def _places(self) -> list[str]:
        return _PLACES if inside_repository(self.w.core.workspace.root) else _PLACES[:1]

    def start(self) -> None:
        if self.sessions is not None:
            self._submit(self._read_leftovers, then=self._show_leftovers)

    def build_panel(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.visible_if(w.ag_has_left, lambda: vb.tree(w.ag_left, detail=False)),
                vb.hstack(
                    lambda: (
                        vb.widget(w.ag_plus),
                        vb.widget(w.ag_more),
                        vb.widget(w.ag_auto),
                    )
                ),
                vb.widget(w.ag_session),
                vb.widget(w.ag_header),
                vb.visible_if(w.rv_active, lambda: w._review.build_section(vb)),
                vb.text_view(w.ag_transcript, follow_tail=True),
                vb.visible_if(w.ag_ask_has, lambda: self._build_ask(vb)),
                vb.visible_if(
                    w.ag_next_show, lambda: vb.hstack(lambda: (vb.widget(w.ag_next_back), vb.widget(w.ag_next)))
                ),
                vb.hstack(
                    lambda: (
                        vb.widget(w.ag_prompt),
                        vb.visible_if(w.ag_busy, lambda: vb.widget(w.ag_cancel)),
                    )
                ),
                vb.visible_if(w.ag_matches_show, lambda: vb.list(w.ag_matches, selectable=True)),
                vb.hstack(lambda: self._build_options(vb)),
                vb.visible_if(w.ag_usage_show, lambda: vb.widget(w.ag_usage)),
            )
        )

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
                vb.visible_if(w.ag_issue_show, lambda: vb.widget(w.ag_issue)),
                vb.form(
                    lambda: (
                        vb.visible_if(w.ag_may_continue, lambda: vb.form_row("Session", w.ag_past)),
                        vb.visible_if(w.ag_is_new, lambda: vb.form_row("Agent", w.ag_agent)),
                        vb.visible_if(w.ag_projects_show, lambda: vb.form_row("Project", w.ag_project)),
                        vb.visible_if(w.ag_is_new, lambda: vb.form_row("Works in", w.ag_place)),
                    )
                ),
                vb.widget(w.ag_new_auto),
                vb.hstack(
                    lambda: (vb.spacer(), vb.widget(w.ag_cancel_new), vb.widget(w.ag_start))
                ),
            )
        )

    def _event_from_thread(self, session_id: int, event: object) -> None:
        self.w._post(lambda: self._event(session_id, event))

    def _ask_from_thread(self, session_id: int, command: str, arguments: dict, answer) -> None:
        self.w._post(lambda: self._approval(session_id, command, arguments, answer))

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
            )
            self._views[session_id] = view
            self._show_choices()
        return view

    def _event(self, session_id: int, event: object) -> None:
        view = self._view(session_id)
        if view is None:
            return
        view.apply(event)
        if isinstance(event, Quota):
            self._quotas[view.title] = event
        if isinstance(event, (TurnEnded, SessionEnded)):
            self.w._review.turn_ended(session_id)
            self._turn_over(view, event)
        self._select_if_none(session_id)
        if isinstance(event, PermissionAsk) and not event.auto:
            self.w._reveal_panel("agents")
        self._render_soon(session_id)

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

    def _approval(self, session_id: int, command: str, arguments: dict, answer) -> None:
        view = self._view(session_id)
        if view is None:
            answer(False)
            return
        view.add_approval(command, arguments, answer)
        self._select_if_none(session_id)
        self.w._reveal_panel("agents")
        self._rendered_if_current(session_id)

    def _select_if_none(self, session_id: int) -> None:
        if self._current is None:
            self._select(session_id)

    def _rendered_if_current(self, session_id: int) -> None:
        if session_id == self._current:
            self._render()
        else:
            self._show_choices()

    def _current_view(self) -> SessionView | None:
        return self._views.get(self._current) if self._current is not None else None

    def _choice_labels(self) -> dict[str, int]:
        """The combo's entries; a session that is not shown and waits for an answer gets a dot."""

        def label(view: SessionView) -> str:
            waiting = view.pending and view.id != self._current
            return f"{view.label} \u25cf" if waiting else view.label

        return {label(view): view.id for view in self._views.values()}

    def _show_choices(self) -> None:
        labels = self._choice_labels()
        self._showing = True
        try:
            self.w.ag_session.options = list(labels)
            view = self._current_view()
            if view is not None:
                self.w.ag_session.value = next(
                    label for label, session_id in labels.items() if session_id == view.id
                )
        finally:
            self._showing = False

    def _select(self, session_id: int | None) -> None:
        self._current = session_id
        self._show_choices()
        self._render()

    def _picked(self, label: str | None) -> None:
        labels = self._choice_labels()
        if self._showing or label is None or label not in labels:
            return
        self._current = labels[label]
        self._show_choices()
        self._render()

    def _render(self) -> None:
        w = self.w
        view = self._current_view()
        w.ag_header.value = header_text(view)
        w.ag_transcript.set_text(
            view.transcript.markdown() if view else "", markdown=prism.has_markdown
        )
        self._show_pending(view.pending[0] if view and view.pending else None)
        busy = view is not None and view.busy
        w.ag_busy.value = busy
        w.ag_next.value = waiting_text(view.waiting) if view else ""
        w.ag_next_show.value = bool(w.ag_next.value)
        self._show_auto(view)
        self._show_options(view.options if view else ())
        w.ag_usage.value = self._status(view) if view else ""
        w.ag_usage_show.value = bool(w.ag_usage.value)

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
        names = pending.names[:_ASK_BUTTONS] if pending is not None else ()
        for index, (button, show) in enumerate(self._ask):
            name = names[index] if index < len(names) else None
            button.text = name or ""
            show.value = name is not None

    def _ask_clicked(self, index: int, clicks: int) -> None:
        """Changing a button's text notifies its observers too: only a new click counts."""
        if clicks == self._ask_clicks[index]:
            return
        self._ask_clicks[index] = clicks
        self._answer_pending(index)

    def _answer_pending(self, index: int) -> None:
        view = self._current_view()
        if view is None or not view.pending or time.monotonic() < self._settled_at:
            return
        key = view.pending[0].key
        if key in view.asks:
            self._choose_option(view, key, index)
        else:
            self._decide(view, key, index == 0)

    def _show_auto(self, view: SessionView | None) -> None:
        running = self.sessions.get(view.id) if view is not None else None
        on = running is not None and running.session is not None and running.session.auto
        self._showing = True
        try:
            self.w.ag_auto.value = on
        finally:
            self._showing = False

    def link_clicked(self, target: str) -> None:
        """A link in the chat: only a tool call's diff and a thought of the shown session open, so
        a link the agent wrote itself can at most open one of those."""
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

    def _choose_option(self, view: SessionView, key: str, index: int) -> None:
        ask = view.asks[key]
        option_id, name, _kind = ask.options[index]
        running = self.sessions.get(view.id)
        if running.session is not None:
            running.session.answer(ask.id, option_id)
        view.transcript.resolve(key, f"chose {name}")
        self._answered(view, key)

    def _decide(self, view: SessionView, key: str, allowed: bool) -> None:
        view.approvals[key](allowed)
        view.transcript.resolve(key, "allowed" if allowed else "denied")
        self._answered(view, key)

    def _answered(self, view: SessionView, key: str) -> None:
        view.answered(key)
        if view.pending:
            self._settled_at = time.monotonic() + _SETTLE_SECONDS
        self._rendered_if_current(view.id)

    def _open_diff(self, call_id: str, diffs: tuple[Diff, ...]) -> None:
        if not diffs:
            return
        done: concurrent.futures.Future = concurrent.futures.Future()
        done.set_result(diff_text(diffs))
        self.w._git._show_diff(f"diff:agent:{diffs[0].path}", done)

    def _plus(self) -> None:
        self._open_new_popup(None)

    def start_for(self, task: Task) -> None:
        """Asks which agent takes `task`, then starts it in a worktree with the task's prompt."""
        self._open_new_popup(task)
        self.w.ag_new_auto.value = False  # strangers write issues and logs: the user looks at each command
        if "worktree" in self.w.ag_place.options:
            self.w.ag_place.value = "worktree"

    def _open_new_popup(self, task: Task | None) -> None:
        w = self.w
        self._task = task
        self._fill_new_popup()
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
        self._project_chosen(shown(own))
        self._past_chosen(NEW_SESSION)

    def _start_clicked(self) -> None:
        w = self.w
        agent = self._agent_names.get(w.ag_agent.value)
        past = self._past.get(w.ag_past.value)
        w.ag_popup.open = False
        if past is not None:
            self._submit(
                self.sessions.resume, past, w.ag_new_auto.value, then=self._resumed, worker=self._opener
            )
            return
        if agent is None:
            w.status.value = "Choose an agent first"
            return
        self._submit(
            self.sessions.open,
            agent,
            w.ag_place.value,
            w.ag_new_auto.value,
            project=self._projects.get(w.ag_project.value) if self._task is None else None,
            then=functools.partial(self._started, self._task),
            worker=self._opener,
        )

    def _started(self, task: Task | None, session_id: int) -> None:
        self._opened(session_id)
        view = self._views.get(session_id)
        if task is not None and view is not None:
            view.task = task
            self._prompt(view, task.prompt, [])

    def _resumed(self, session_id: int) -> None:
        self._opened(session_id)
        self.start()  # its worktree is no longer a leftover

    def _opened(self, session_id: int) -> None:
        self._view(session_id)
        self._select(session_id)

    def _prompt_entered(self, text: str) -> None:
        if not self._completion.accept():
            self.submit(text)

    def submit(self, text: str) -> None:
        view = self._current_view()
        text = text.strip()
        if view is None or not text:
            return
        files, images = self._files_for(text), self._images.named(text)
        if view.busy:
            view.waiting.append(Waiting(text, files, images, self._images.take()))
            self._rendered_if_current(view.id)
        elif self._prompt(view, text, files, images):
            self._images.take()
        else:
            return
        self.w.ag_prompt.value = ""

    def _turn_over(self, view: SessionView, event: object) -> None:
        """The next message goes, unless the user stopped the agent or it failed: they decide then."""
        if not view.waiting:
            return
        if isinstance(event, TurnEnded) and not view.stopped and event.stop_reason not in ("cancelled", "error"):
            message = view.waiting.pop(0)
            if not self._prompt(view, message.text, message.files, message.images):
                view.waiting.insert(0, message)
        elif view.id == self._current:
            self._take_back()

    def _take_back(self) -> None:
        """The last message waiting returns to the prompt."""
        view = self._current_view()
        if view is None or not view.waiting:
            return
        if self.w.ag_prompt.value.strip():
            self.w.status.value = "Send or clear what the prompt holds first"
            return
        message = view.waiting.pop()
        self._images.restore(message.pasted)
        self.w.ag_prompt.value = message.text
        self._rendered_if_current(view.id)

    def _image_refusal(self) -> str:
        view = self._current_view()
        session = self.sessions.get(view.id).session if view is not None else None
        return "This agent takes no pictures" if session is not None and session.takes_images is False else ""

    def _prompt(
        self,
        view: SessionView,
        text: str,
        files: list[tuple[pathlib.Path, str]],
        images: list[PromptImage] = [],
    ) -> bool:
        session = self.sessions.get(view.id).session
        try:
            if session is None:
                raise RuntimeError("the agent session is not running")
            session.prompt(text, files, images)
        except RuntimeError as error:
            view.transcript.add(Notice(str(error)))
        else:
            view.transcript.add_user(text)
            view.busy, view.stopped = True, False
        self._rendered_if_current(view.id)
        return view.busy

    def _files_for(self, text: str) -> list[tuple[pathlib.Path, str]]:
        """The open file with its selection, and the files the prompt names with an @."""
        active = self._active_file()
        named = mentioned(text, self.w.core.workspace.files()) if "@" in text else []
        shown = {path.as_posix() for path, _selection in active}
        return active + [(pathlib.Path(path), "") for path in named if path not in shown]

    def _active_file(self) -> list[tuple[pathlib.Path, str]]:
        w = self.w
        path = w.current_path
        document = w._documents.get(path) if path is not None else None
        if document is None or path in w._library:
            return []
        return [(pathlib.Path(path), selected_text(document.text, document.selection))]

    def _cancel_turn(self) -> None:
        view = self._current_view()
        session = self.sessions.get(view.id).session if view is not None else None
        if session is not None:
            view.stopped = True
            session.cancel()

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
        elif label == "Review" and view.project:
            self.w.status.value = f"Open {view.project} to review {view.branch}; here you can merge or discard it"
        elif label == "Review":
            self.w._review.start(view.id)
        elif label == "Pull request…":
            self._pull_request(view)
        elif label == "Discard" and view.branch:
            self.ask_discard(view.id)
        elif label in _SESSION_CALLS:
            self._run_session_call(view, label)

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

        self.w._git.new_pull_request(
            GitHub(wt.path),
            title=view.task.pr_title if view.task else "",
            body=view.task.pr_body if view.task else "",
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
        self._discarding = discard
        self.w.ag_discard_text.value = f"Discard {branch}? The work in it is deleted."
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
            self._event(session_id, Notice(message))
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
        w = self.w
        try:
            name = pathlib.Path(target).relative_to(w.core.workspace.root.resolve()).as_posix()
        except ValueError:
            return None
        if name not in w._modified:
            return None
        text: concurrent.futures.Future = concurrent.futures.Future()
        w._post(lambda: text.set_result(self._unsaved_text(name)))
        try:
            return text.result(_READ_SECONDS)
        except concurrent.futures.TimeoutError:
            return None

    def _unsaved_text(self, name: str) -> str | None:
        document = self.w._documents.get(name)
        return document.text if document is not None and name in self.w._modified else None

    def _read_leftovers(self) -> list:
        try:
            return self.sessions.leftovers()
        except Exception:
            _LOGGER.exception("cannot list the leftover worktrees")
            return []

    def _show_leftovers(self, worktrees: list) -> None:
        w = self.w
        self._leftovers = worktrees
        w.ag_has_left.value = bool(worktrees)
        w.ag_left_source.show_rows([self._leftover_row(wt) for wt in worktrees])
        w.ag_left.refresh()

    def _leftover_row(self, wt) -> tuple[str, list[tuple[str, Callable[[], None]]]]:
        keys = " ".join(
            f"[{glyph} {name}]"
            for glyph, name in zip(_LEFTOVER_GLYPHS, _LEFTOVER_ACTIONS)
        )
        calls = [
            lambda: self._leftover(self.sessions.merge_leftover, wt),
            lambda: self.ask_discard_leftover(wt),
            lambda: self.w._review.start(wt),
        ]
        return f"{wt.branch} (leftover worktree)   {keys}", list(zip(_LEFTOVER_GLYPHS, calls))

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
        self._opener.shutdown(wait=False, cancel_futures=True)

    def _submit(self, call, *args, then, worker=None, **more) -> None:
        w = self.w
        future = (worker or w._runner).submit(call, *args, **more)
        future.add_done_callback(lambda done: w._post(lambda: self._done(done, then)))

    def _done(self, future, then) -> None:
        try:
            result = future.result()
        except Exception as error:
            self.w.status.value = f"agents: {error}"
            return
        then(result)
