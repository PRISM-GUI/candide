"""`candide --manager`: the user's projects, one chat with their agents, and every question that waits for
the user (docs/superpowers/specs/2026-12-23-manager-window-design.md, part 3)."""

from __future__ import annotations

import collections
import functools
import logging
import pathlib
import queue
import secrets
import string
import textwrap
import threading
import time
from collections.abc import Callable, Collection, Sequence
from concurrent.futures import Future
from dataclasses import dataclass, field, replace

import prism
from prism import icons

from candide.agents.asked import approval_line, approval_whole
from candide.agents.attachments import Attached
from candide.agents.events import Option, OptionsChanged, Prompted, SessionEnded, TurnEnded
from candide.agents.history import History, Past
from candide.agents.progress import Progress, progress_line
from candide.core.agents import AgentSpec, load_agents
from candide.core.last_word import LastWord
from candide.core.recent import RecentFolders
from candide.core.settings import Settings, user_only
from candide.manager.chat import Prompt, Report, Said, Words, cut, report
from candide.manager.kept import Kept
from candide.manager.link import Link
from candide.manager.manager_agent import Manager, manager_project
from candide.manager.news import BY_MANAGER, WAKE, said_by_user
from candide.manager.project_commands import ADD, NEW, SEND, ProjectCommands
from candide.manager.project_list import MANAGER, Project, addressed
from candide.ui.agent_attachments import Attachments
from candide.ui.agent_completion import Match, completed
from candide.ui.agent_status import current_name, own_option, value_names
from candide.ui.agent_transcript import OUTPUT_LINK, THINKING_LINK, ChatTones, attached_markdown, chat_tones
from candide.ui.agents_window import NEW_SESSION, diff_text, past_label
from candide.ui.chat_pictures import ChatPictures
from candide.ui.git_view import DIFF_LANGUAGE
from candide.ui.manager_desk import ManagerDesk
from candide.ui.manager_rows import ALL, ProjectRows, Row, looks
from candide.ui.manager_talk import Talk
from candide.ui.quick_open import distinct, moved, rank
from candide.ui.code_font import CodeFont
from candide.ui.settings_window import apply_look, is_light
from candide.ui.start_window import shown

_LOGGER = logging.getLogger(__name__)
_BUTTONS = 4
_LAST_WRITE_SECONDS = 2.0
_MOST_FOUND = 12  # names under the prompt, on two lines at most
_OPTIONS = {"model": "model", "effort": "thought_level"}  # the window's field, the option's category
_SETTLE_SECONDS = 0.5  # a click sooner after the question changed was meant for another
_DRAW_SECONDS = 0.1  # between two drawings of a conversation that grows
_LONGEST_QUESTION = 300  # characters: the buttons stay in sight
_CHANGES_LINK, _DIFF_LINK, _PICK_LINK = "changes:", "diff:", "pick:"
_AGAIN_LINK, _EDIT_LINK, _DROP_LINK, _TAKE_LINK, _NOW_LINK = "again:", "edit:", "drop:", "take:", "now:"  # and an id no agent can guess
_LOST = "its project ended, or was stopped, before its agent had it"
_AT_WORK = ("starting", "idle", "working", "asks you", "not answering")
_NOTHING_YET = (
    "Write what you want: the **manager**, an agent, gives the work to your projects' agents and follows it.\n\n"
    "To write to one project's agent yourself, begin with *@* and its name, or click it in the list."
)
_READING = "Reading your projects…"
_GONE = "*Its project no longer tells of this agent: it ended, or the project was stopped.*"
_NO_PROJECT = f"Add your projects with **+**.\n\n{_NOTHING_YET}"
_MARKUP = str.maketrans({character: "\\" + character for character in string.punctuation})
_ALL_KEY = "all"  # the whole chat's tab; the others' are folders, which no word can be
_START = "start"  # stands in for the chats while none is open
_MOST_ASKED = 60  # characters of a worker's task, after its name in the list
TRUST = "Trust this folder"
OPEN, CHANGES, STOP_TURN, AUTO = "Open in Candide", "Changes", "Stop its turn", "Auto-approve"
ITS_AGENT = "Its agent, its conversation…"
ANEW = "New conversation"
CLEAR = "Clear this chat"  # of all the projects
_ANEW_TYPED = ("/clear", "/new")  # as in the agents' own programs
AGAIN = "Show Its Chat Again"  # from the start, as the project tells it: for a chat that looks wrong
STOP, REMOVE = "Stop the project", "Remove from the list"

_TRUSTED = {"session": None, "kind": "trust", "id": 0}  # a question of this window, not of an agent


@dataclass
class _Followed:
    """A project of the list, and what the window knows of it."""

    link: Link | Manager
    talk: Talk = field(default_factory=Talk)
    changed: int = 0  # files, after its agent's last turn
    answered: set[tuple] = field(default_factory=set)  # questions answered here, till the project says so
    sending: dict[str, str] = field(default_factory=dict)  # messages on their way, by id
    work: int | None = None  # the session whose turn was given from this window
    over: str | None = None  # why that turn ended, "" when well, until the manager agent is told
    asked: set[tuple] = field(default_factory=set)  # questions the manager agent was told of
    before: dict[int, object] = field(default_factory=dict)  # by session, its last prompt told again, or how it ended
    how: str = "not started"  # its picture's, when last looked at
    ask_trust: bool = False  # the user wants it to work: they are asked whether they trust its folder

    @property
    def project(self) -> Project:
        return self.link.project

    @property
    def folder(self) -> str:
        """As the chat has it."""
        return str(self.link.project.folder)

    def questions(self) -> list[dict]:
        mine = [_TRUSTED] if self.ask_trust and self.link.picture.how == "not trusted" else []
        return [*mine, *(each for each in self.link.picture.questions if _key(each) not in self.answered)]


def _key(question: dict) -> tuple:
    return question["session"], question["kind"], question["id"]


def _choices(question: dict) -> list[tuple[str, str]]:
    """(what is answered, what the button says) each; a refusal among them when the agent offers one."""
    if question["kind"] == "trust":
        return [("trust", "Trust it"), ("later", "Not now")]
    if question["kind"] != "permission":
        return [("allow", "Allow"), ("refuse", "Refuse")]
    options = question["options"]
    refusals = [each for each in options if str(each[2]).startswith("reject")]
    offered = options[:_BUTTONS]
    if refusals and not any(each in refusals for each in offered):
        offered = [*offered[:-1], refusals[0]]
    return [(id, name) for id, name, _kind in offered]


def _asked(question: dict) -> str:
    if question["kind"] == "permission":
        return question["title"]
    if question["command"] == ADD:
        new = question["arguments"]
        made = ", a new folder," if new["made"] else ""
        return (
            f"Add {new['folder']}{made} to your projects, with {new['agent']}?\n"
            "You then trust that folder: its agent works there, and building it runs the programs its files name."
        )
    if question["command"] == NEW:
        new = question["arguments"]
        answers = ", ".join(f"{name}: {answer}" for name, answer in new["answers"].items())
        return (
            f"Make {new['folder']} from Candide's template {new['template']}, and add it to your projects, with {new['agent']}?\n"
            + (f"{answers}\n" if answers else "")
            + "You then trust that folder: its agent works there, and building it runs the programs its files name."
        )
    if question["command"] == SEND and question["arguments"].get("as_user"):
        return _ask_in_your_name(question["arguments"])
    line, whole = f"Run {approval_line(question['command'], question['arguments'])}", approval_whole(question["arguments"])
    return f"{line}\n\n{whole}" if whole else line


def _ask_in_your_name(said: dict) -> str:
    now = " Its turn is stopped for it." if said["urgent"] else ""
    return (
        f"Say this to the agent of {said['project']} ({said['folder']}), as your own words?\n"
        f"The manager wrote it. The agent takes it as said by you, with your consent for what it says.{now}\n\n"
        + textwrap.indent(said["text"], "  ", lambda _line: True)
    )


def _ask_trust(folder: str) -> str:
    return (
        f"Do you trust {folder}?\n"
        "Its agent works there, and building it runs the programs its files name. Until you do, nothing starts there."
    )


def _one_line(text: str) -> str:
    """Another text than `text` when it does not fit: the whole must then show too."""
    line = " ".join(text.split())
    return line if len(line) <= _LONGEST_QUESTION else line[:_LONGEST_QUESTION] + "…"


def _entry(who: str, *paragraphs: str) -> str:
    """An item of a list: whatever its text opens, code or a tag, ends with it, and nothing in it looks like
    someone else's entry."""
    return "\n\n".join([f"- {who}", *(textwrap.indent(each, "  ") for each in paragraphs if each)])


def _link(words: str, target: str) -> str:
    return f"[{words}](<{target}>)"


@dataclass(frozen=True)
class _About:
    """What the chat says of a project besides its words."""

    name: str
    changed: int  # files, said under its last answer
    sending: Collection[str]  # ids of messages on their way
    waiting: str | None  # the message that can be taken back
    first: str | None = None  # the one that goes next


def chat_markdown(entries: list[Said], projects: dict[str, _About]) -> str:
    """`projects`: those listed, by folder."""
    last = {said.project: index for index, said in enumerate(entries) if said.kind == "agent"}

    def one(index: int, said: Said) -> str:
        about = projects.get(said.project)
        name = (about.name if about is not None else pathlib.PurePath(said.project).name).translate(_MARKUP)
        if said.kind == "failed":
            return _entry(f"*{name}: {_plain(said.text)}*")
        if said.kind != "agent":
            who = MANAGER if said.text.startswith(BY_MANAGER) else "you"
            return _entry(f"**{who} → {name}**", said.text.removeprefix(BY_MANAGER).replace("\n", "  \n"), attached_markdown(said.attached), _fate(said, about))
        files = about.changed if about is not None and last[said.project] == index else 0
        changed = _link(f"{files} file{'s' if files > 1 else ''} changed", f"{_CHANGES_LINK}{about.name}") if files else ""
        return _entry(f"**{name}**", said.text, changed)

    return "\n\n".join(one(index, said) for index, said in enumerate(entries))


def _plain(text: str) -> str:
    return " ".join(text.split()).translate(_MARKUP)


def _fate(said: Said, about: _About | None) -> str:
    """Where a message is that its agent does not have yet, and what can be done."""
    if said.kind == "you":
        return ""
    if said.kind == "unsent":
        acts = [("Send again", _AGAIN_LINK), ("Edit", _EDIT_LINK)] if about is not None else []
        return " · ".join([
            f"*not sent: {_plain(said.why)}*", *(_link(words, act + said.id) for words, act in [*acts, ("Drop", _DROP_LINK)]),
        ])
    if about is not None and said.id in about.sending:
        return "*being sent*"
    back = f" · {_link('Take back', _TAKE_LINK + said.id)}" if about is not None and about.waiting == said.text else ""
    now = f" · {_link('Deliver now', _NOW_LINK + said.id)}" if about is not None and about.first == said.text else ""
    return f"*waiting*{now}{back}"


def names_line(names: list[str], chosen: int) -> tuple[str, list[tuple]]:
    """In one row, whatever their number: each a link, the one Enter takes in bold."""
    text, spans = "", []
    for index, name in enumerate(names):
        begin = len(text.encode())
        text += f"@{name}"
        end = len(text.encode())
        spans.append((begin, end, "strong") if index == chosen else (begin, end, "link", f"{_PICK_LINK}{index}"))
        text += "   "
    return text, spans


@dataclass
class _Page:
    """An open chat: its own document, and the pictures named in it."""

    document: object
    pictures: ChatPictures
    text: str = ""


def _worker_how(view) -> str:
    if view.pending:
        return "asks you"
    if view.activity.working:
        return "working"
    return "ended" if view.activity.ended else "idle"


def _with_progress(note: str, view, subs: list) -> str:
    """How far an agent is in its plan, with the sub-agents it leads, before the row's note. No minutes: a row is drawn
    again on news only."""
    line = progress_line(view.progress if view is not None else Progress(), [each.progress for each in subs], None)
    return "  ".join(part for part in (line, note) if part)


def _worker_key(project: _Followed, session: int) -> str:
    return f"{project.folder} · {session}"


def _pause(took: float) -> float:
    """Seconds before the next drawing: other work gets as long as a slow one took."""
    return max(_DRAW_SECONDS, took)


def manager_window(read: Callable[[], Kept], **how) -> ManagerWindow:
    """A window with its own list: PRISM's trees are declared on the class. `how`: ManagerWindow's."""

    class Window(ManagerWindow):
        rows_source = ProjectRows()
        rows = prism.tree_field(rows_source)

    return Window(read, **how)


class ManagerWindow(prism.Model):
    """Made by `manager_window`, which adds `rows` and `rows_source`."""

    layout = prism.dock_layout(prism.dock_split(prism.dock_group("projects"), prism.dock_group(_START), sizes=[0.24, 0.76]))
    plus = prism.button("+", primary=False, tooltip="Add a project")
    menu = prism.context_menu([])
    chats = prism.list_field([])  # the keys of the open chats: each a tab of the dock
    chat_shown = prism.field("")  # the one used last, to which the prompt goes
    no_chat = prism.label("Click the manager or a project in the list to open its chat.", wrap=True)
    to_whom = prism.label("")
    chat_menu = prism.context_menu([])
    ask_has = prism.field(False)
    ask_text = prism.label("", wrap=True)
    ask_whole = prism.document("")  # what is asked, when it is not all in the line above: nothing is allowed unseen
    ask_whole_has = prism.field(False)
    ask_0 = prism.button("")
    ask_1 = prism.button("", primary=False)
    ask_2 = prism.button("", primary=False)
    ask_3 = prism.button("", primary=False)
    ask_show_0 = prism.field(False)
    ask_show_1 = prism.field(False)
    ask_show_2 = prism.field(False)
    ask_show_3 = prism.field(False)
    prompt = prism.text_area(
        "", rows=1, max_rows=10, mono=False, placeholder="To the agent of the chat shown, or @project",
        tooltip="Enter sends, Shift+Enter starts a new line. It goes to the agent of the chat shown, the manager in All projects.",
    )
    attached_show = prism.field(False)
    # Under a project's conversation, what waits for its agent's turn to end: in it, the agent's words would come above
    waiting_text = prism.document("")
    waiting_show = prism.field(False)
    matches = prism.document("")
    matches_show = prism.field(False)
    model = prism.choice([], placeholder="Model", tooltip="The model of the manager")
    model_show = prism.field(False)
    effort = prism.choice([], placeholder="Effort", tooltip="How long the manager thinks")
    effort_show = prism.field(False)
    anew = prism.link(ANEW)
    anew_show = prism.field(False)
    no_model = prism.label("")  # why neither can be chosen
    no_model_show = prism.field(False)
    status = prism.label("")
    diff_popup = prism.popup(modal=True, width=900)
    diff_title = prism.label("")
    diff_text = prism.document("")
    diff_close = prism.button("Close", primary=False)
    add_popup = prism.popup(modal=True, width=520)
    add_folder = prism.choice([], placeholder="A folder")
    add_other = prism.button("Another folder…", primary=False)
    add_agent = prism.choice([], placeholder="Agent")
    add_go = prism.button("Add")
    add_cancel = prism.button("Cancel", primary=False)
    agent_popup = prism.popup(modal=True, width=460)
    agent_text = prism.label("The manager is an agent of its own. Which one?", wrap=True)
    agent_choice = prism.choice([], placeholder="Agent")
    agent_talk = prism.choice([NEW_SESSION])
    agent_talk_show = prism.field(False)
    agent_go = prism.button("Use it")
    agent_cancel = prism.button("Cancel", primary=False)
    leave_popup = prism.popup(modal=True, width=460)
    leave_text = prism.label("", wrap=True)
    leave_go = prism.button("Leave them at work")
    leave_stop = prism.button("Stop them", primary=False)
    leave_cancel = prism.button("Cancel", primary=False)
    calls = prism.channel(0)

    def __init__(
        self,
        read: Callable[[], Kept],
        link: Callable[..., Link] = Link,
        manager: Callable[..., Manager] = Manager,
        recent: RecentFolders | None = None,
        agents: list[AgentSpec] | None = None,
        choose_files: Callable | None = None,
        quit: Callable[[], None] | None = None,
        settle: float = _SETTLE_SECONDS,
    ):
        """`read` is called aside: the disk of the user's home may not answer."""
        super().__init__()
        self.manager: _Followed | None = None  # until all is read; `_projects`, `_chat` and `_choice` are there with it
        self._made: list[Manager] = []  # none or one, before it is `manager`
        self.failure: Exception | None = None  # of `read`: the window closes then
        self._link = link
        self._recent = recent or RecentFolders()
        self._agents = agents if agents is not None else load_agents()
        self._choose_files, self._quit = choose_files or prism.choose_files, quit or prism.quit
        self.settle = settle
        self._followed: dict[pathlib.Path, _Followed] = {}
        self._folders: dict[str, pathlib.Path] = {}  # by label, in the add popup
        self._question: tuple[pathlib.Path, tuple] | None = None  # the one shown
        self._question_since = 0.0
        self._stopping = False  # to quit once all are stopped
        self._draw_later: threading.Timer | None = None
        self._draw_after = 0.0
        self._waiting_shown = ""  # the markdown of waiting_text
        self._found: list[str] = []  # names under the prompt
        self._match = 0  # the one of them Enter takes
        self._past: dict[str, str] = {}  # conversations of the agent in the popup, by label
        self._showing = False
        self._closed = False
        self._posted: queue.SimpleQueue = queue.SimpleQueue()
        self._attachments = Attachments(self, self.prompt, self.attached_show, self.post)
        self._files: dict[str, list[Attached]] = {}  # what went with the messages that are not taken up yet, by id
        self._ask = [(getattr(self, f"ask_{index}"), getattr(self, f"ask_show_{index}")) for index in range(_BUTTONS)]
        self.diff_text.set_language(DIFF_LANGUAGE)
        self._tones = ChatTones()  # of the chat, as the settings read aside say
        self._submit_after = False  # the manager's agent is chosen for a message that waits in the prompt
        self._savers: list[LastWord] = []
        self._pages: dict[str, _Page] = {}  # by key, as `chats` has them
        self._shown_rows: list[Row] = []
        self._expanded: set[str] = set()  # rows opened once: the user may close them again
        self._light = False
        self.desk = ManagerDesk(self)
        self.agent_choice.options = [spec.title for spec in self._agents]
        self.add_agent.options = [spec.title for spec in self._agents]
        self._wire()
        self._open_chat(_ALL_KEY)
        self._read_aside(lambda: user_only().current, self._look_read)
        threading.Thread(target=self._read_kept, args=(read, manager), name="candide-manager-reads", daemon=True).start()

    def _look_read(self, settings: Settings) -> None:
        apply_look(settings)
        self._tones = chat_tones(settings)
        self._set_light(is_light(settings))
        prism.on_theme_change(lambda name: self.post(lambda: self._set_light(name == "light")))  # that of the system, when it is followed
        CodeFont().show(settings.font)

    def _read_kept(self, read: Callable[[], Kept], make: Callable[..., Manager]) -> None:
        try:
            kept = read()
            link = make(
                manager_project(kept.choice.agent), self._told_from_thread, ProjectCommands(self.desk).register, self._agents,
            )
        except Exception as error:
            self.post(functools.partial(self._not_read, error))
            return
        self._made.append(link)
        if self._closed:
            link.close()
        self.post(functools.partial(self._begin, kept, link))

    def _not_read(self, error: Exception) -> None:
        self.failure = error
        self._quit()

    def _begin(self, kept: Kept, link: Manager) -> None:
        self._projects, self._chat, self._choice = kept.projects, kept.chat, kept.choice
        for name, each in (("chat", kept.chat), ("list of projects", kept.projects), ("choice of an agent", kept.choice)):
            self._savers.append(LastWord(each.write, functools.partial(self._not_saved, name)))  # its folder may be slow
            each.save = self._savers[-1].put
        self.manager = _Followed(link, Talk(said_by_user))
        self._find_lost(self.manager)  # it does not run: what waited for it is not sent
        self._list_changed()
        if kept.projects.trouble:
            self.status.value = kept.projects.trouble
        self.rows.expand(self.rows_source.node_of(self.manager.folder))
        self._chat_switched()

    def _has_read(self) -> bool:
        """Else the status bar says why nothing happens."""
        if self.manager is None:
            self.status.value = "Your projects are still being read: the disk of your home is slow to answer"
        return self.manager is not None

    def _wire(self) -> None:
        self.calls.observe(lambda _value: self._run_posted())
        self.rows.observe_selection(lambda _rows: self._row_chosen())
        self.chats.observe_remove(lambda *_told: self._chats_closed())
        self.chat_shown.observe(lambda _key: self._chat_switched())
        self.menu.on_open(self.menu_items)
        self.menu.on_choice(self.menu_choice)
        self.chat_menu.on_open(self._chat_menu_items)
        self.chat_menu.on_choice(self._chat_menu_choice)
        self.prompt.on_submit(lambda _text: self.submit())
        self.prompt.observe(self._typed)
        self.prompt.on_key(self._key)
        self.matches.set_link_click(self._match_clicked)
        self.waiting_text.set_link_click(self.link_clicked)
        self.add_folder.observe(self._folder_chosen)
        self.agent_choice.observe(lambda _title: self._offer_talks())
        for name in _OPTIONS:
            getattr(self, name).observe(functools.partial(self._option_chosen, name))
        for index, (button, _show) in enumerate(self._ask):
            button.observe(lambda _clicks, index=index: self._answer(index))
        for button, act in (
            (self.plus, self._ask_add),
            (self.anew, self._start_over),
            (self.add_other, lambda: self._choose_files(self._folder_picked, kind="folder", title="Add a project")),
            (self.add_go, self._add),
            (self.add_cancel, lambda: setattr(self.add_popup, "open", False)),
            (self.diff_close, lambda: setattr(self.diff_popup, "open", False)),
            (self.agent_go, self._agent_chosen),
            (self.agent_cancel, lambda: setattr(self.agent_popup, "open", False)),
            (self.leave_go, self._quit),
            (self.leave_stop, self._stop_all),
            (self.leave_cancel, lambda: setattr(self.leave_popup, "open", False)),
        ):
            button.observe(lambda _clicks, act=act: act())

    # What it looks like

    def view(self, vb) -> None:
        vb.vstack(lambda: (
            vb.dock(
                self.layout, [("projects", "Projects", self._build_list)], documents=self.chats, document=self._build_page,
                title=self._title, tooltip=self._tooltip, start=(_START, "Chats", self._build_start), current=self.chat_shown,
            ),
            vb.part(lambda: self._build_prompt(vb)),
            vb.status_bar(lambda: vb.widget(self.status)),
        ))
        vb.popup(self.add_popup, self._build_add)
        vb.popup(self.diff_popup, self._build_diff)
        vb.popup(self.agent_popup, self._build_agent)
        vb.popup(self.leave_popup, self._build_leave)

    def _build_list(self, vb) -> None:
        vb.vstack(lambda: (
            vb.hstack(lambda: (vb.widget(self.plus), vb.spacer())),
            vb.tree(self.rows, detail=False, filter=True),
            vb.context_menu(self.menu),
        ))

    def _build_page(self, vb, key: str) -> None:
        page = self._pages.get(key) or self._page(key)
        vb.vstack(lambda: (vb.text_view(page.document, follow_tail=True), vb.context_menu(self.chat_menu)))

    def _build_start(self, vb) -> None:
        vb.vstack(lambda: (vb.widget(self.no_chat), vb.spacer()))

    def _build_prompt(self, vb) -> None:
        """Under the chats: one prompt for all of them, to the agent of the one shown."""
        vb.vstack(lambda: (
            vb.visible_if(self.waiting_show, lambda: vb.text_view(self.waiting_text, rows=3)),
            vb.visible_if(self.ask_has, lambda: self._build_question(vb)),
            vb.visible_if(self.matches_show, lambda: vb.text_view(self.matches, rows=2)),
            vb.visible_if(self.attached_show, lambda: self._attachments.build(vb)),
            vb.widget(self.prompt),
            vb.hstack(lambda: (
                vb.widget(self.to_whom),
                vb.visible_if(self.model_show, lambda: vb.widget(self.model)),
                vb.visible_if(self.effort_show, lambda: vb.widget(self.effort)),
                vb.visible_if(self.no_model_show, lambda: vb.widget(self.no_model)),
                vb.spacer(),
                vb.visible_if(self.anew_show, lambda: vb.widget(self.anew)),
            )),
        ))

    def _build_question(self, vb) -> None:
        def buttons() -> None:
            for button, show in self._ask:
                vb.visible_if(show, lambda button=button: vb.widget(button))
            vb.spacer()

        vb.vstack(lambda: (
            vb.widget(self.ask_text),
            vb.visible_if(self.ask_whole_has, lambda: vb.text_view(self.ask_whole, rows=8)),
            vb.hstack(buttons),
        ))

    def _build_add(self, vb) -> None:
        vb.vstack(lambda: (
            vb.form(lambda: (vb.form_row("Project", self.add_folder), vb.form_row("Its agent", self.add_agent))),
            vb.hstack(lambda: (
                vb.widget(self.add_other), vb.spacer(), vb.widget(self.add_cancel), vb.widget(self.add_go),
            )),
        ))

    def _build_agent(self, vb) -> None:
        vb.vstack(lambda: (
            vb.widget(self.agent_text),
            vb.form(lambda: (
                vb.form_row("Its agent", self.agent_choice),
                vb.visible_if(self.agent_talk_show, lambda: vb.form_row("Conversation", self.agent_talk)),
            )),
            vb.hstack(lambda: (vb.spacer(), vb.widget(self.agent_cancel), vb.widget(self.agent_go))),
        ))

    def _build_diff(self, vb) -> None:
        vb.vstack(lambda: (
            vb.widget(self.diff_title),
            vb.code_editor(self.diff_text, language=DIFF_LANGUAGE, rows=28, read_only=True),
            vb.hstack(lambda: (vb.spacer(), vb.widget(self.diff_close))),
        ))

    def _build_leave(self, vb) -> None:
        vb.vstack(lambda: (
            vb.widget(self.leave_text),
            vb.hstack(lambda: (
                vb.spacer(), vb.widget(self.leave_cancel), vb.widget(self.leave_stop), vb.widget(self.leave_go),
            )),
        ))

    # The logic thread

    def post(self, call: Callable[[], None]) -> None:
        """Any thread: runs `call` on the logic thread."""
        if not self._closed:
            self._posted.put(call)
            self.calls.send(0)

    def _run_posted(self) -> None:
        for _ in range(self._posted.qsize()):  # what comes meanwhile has a call of its own
            try:
                call = self._posted.get_nowait()
            except queue.Empty:
                return
            try:
                call()
            except Exception:
                _LOGGER.exception("the manager's window failed")

    # The projects

    def _list_changed(self) -> None:
        listed = {project.folder: project for project in self._projects.projects()}
        for folder in [folder for folder in self._followed if folder not in listed]:
            self._followed.pop(folder).link.close()
        for folder, project in listed.items():
            if folder not in self._followed:
                self._followed[folder] = _Followed(self._link(project, self._told_from_thread))
            self._followed[folder].link.project = project  # its name, its agent
        for index, key in reversed(list(enumerate(self.chats.to_list()))):
            if not any(key == each.folder or key.startswith(f"{each.folder} · ") for each in self._everyone()) and key != _ALL_KEY:
                self.chats.erase(index)  # its project left the list; a worker that is gone keeps its tab, which says so
        self._show_rows()
        self._draw()

    def _show_rows(self) -> None:
        """When one changed: an agent tells its words one by one."""
        rows = self._rows()
        if rows == self._shown_rows:
            return
        self._shown_rows = rows
        self.rows_source.show(rows)
        self.rows.refresh()
        for row in rows:
            if row.parent not in (None, self._expanded_key(), *self._expanded):
                self._expanded.add(row.parent)  # its first worker shows
                self.rows.expand(self.rows_source.node_of(row.parent))
        self._retitle()

    def _expanded_key(self) -> str | None:
        """The manager's row, opened when the window begins."""
        return self.manager.folder if self.manager is not None else None

    def _rows(self) -> list[Row]:
        waiting = sum(len(each.questions()) for each in self._everyone())
        rows = [Row(_ALL_KEY, ALL, "", f"{waiting} question{'s' if waiting > 1 else ''}" if waiting else "")]
        if self.manager is None:
            return rows
        manager = self.manager
        rows.append(Row(manager.folder, "Manager", manager.link.picture.how, self._note(manager), icon=icons.organization, lead=True))
        for each in self._followed.values():
            workers = each.talk.others(each.link.picture.session)
            note = _with_progress(self._note(each), each.talk.view, [view for _id, view, _asked in workers])
            rows.append(Row(each.folder, each.project.name, each.link.picture.how, note, manager.folder))
            ids = {id for id, _view, _asked in workers}
            led = collections.Counter(view.leader for _id, view, _asked in workers)
            for id, view, asked in workers:
                task = _one_line(asked)[:_MOST_ASKED]
                under = _worker_key(each, view.leader) if view.leader in ids else each.folder
                label = f"Worker {id}" + (f" · {view.base}" if view.base else "") + (f" · leads {led[id]}" if led[id] else "")
                led_by = [other for other_id, other, _asked in workers if other.leader == id]
                rows.append(Row(_worker_key(each, id), label, _worker_how(view), _with_progress(task, view, led_by), under, icons.hubot))
        return rows

    @staticmethod
    def _note(project: _Followed) -> str:
        return project.link.picture.how + ("  auto-approves" if project.link.picture.auto else "")

    def _selected(self) -> _Followed | None:
        """The project of the row selected; None for the whole chat."""
        return self._chat_of(self.rows_source.key_of(self.rows.selected) or _ALL_KEY)[0]

    def _current(self) -> _Followed | None:
        """The project of the chat shown, to whose agent the prompt goes; None for the whole chat."""
        return self._chat_of(self.chat_shown.value or _ALL_KEY)[0]

    def _chat_of(self, key: str) -> tuple[_Followed | None, int | None]:
        """The project of a chat, and the session of its worker when it is one's."""
        for each in self._everyone():
            if key == each.folder:
                return each, None
            for id, _view, _asked in each.talk.others(each.link.picture.session):
                if key == _worker_key(each, id):
                    return each, id
        return None, None

    # The chats, each in a tab

    def _row_chosen(self) -> None:
        key = self.rows_source.key_of(self.rows.selected)
        if key is not None:
            self._open_chat(key)
            if (project := self._selected()) is not None:
                self._want(project)

    def _open_chat(self, key: str) -> None:
        """Or shows it, when it is open."""
        if key not in self.chats.to_list():
            self._page(key)
            self.chats.push(key)
            self._tone_tab(key)
        self.chat_shown.value = key
        self._draw()

    def _page(self, key: str) -> _Page:
        document = self.new_document("")
        document.set_link_click(functools.partial(self.link_clicked, key=key))
        pictures = ChatPictures(document, None, self.post, lambda text: setattr(self.status, "value", text), self._light)
        self._pages[key] = page = _Page(document, pictures)
        return page

    def _shown_page(self) -> _Page | None:
        return self._pages.get(self.chat_shown.value)

    def chat_text(self, key: str | None = None) -> str:
        """As the chat shown has it, or that of `key`."""
        page = self._pages.get(key or self.chat_shown.value)
        return page.document.text if page is not None else ""

    def _chats_closed(self) -> None:
        """The user closed some: what they hold goes."""
        open = set(self.chats.to_list())
        for key in [key for key in self._pages if key not in open]:
            self._pages.pop(key).pictures.stop()

    def _chat_switched(self) -> None:
        self._show_options()
        self._show_anew()
        self._draw_waiting()  # that of the chat shown
        to = self._current() or self.manager
        self.to_whom.value = "" if to is None else "To the manager" if to is self.manager else f"To {to.project.name}'s agent"
        node = self.rows_source.node_of(self.chat_shown.value) if self.rows_source.row(self.chat_shown.value) else None
        if node is not None and self.rows.selected != node:
            self.rows.selected = node

    def _title(self, key: str) -> str:
        """Its tab's title: words only, as the dock takes the icon and the tone apart (`_tab_of`)."""
        return self._tab_of(key)[0]

    def _tab_of(self, key: str) -> tuple[str, str, str]:
        """Its title, its icon ("" for none) and how its agent is ("" for the whole chat)."""
        if key == _ALL_KEY:
            return ALL, "", ""
        project, session = self._chat_of(key)
        if project is None:
            return "Gone", "", ""
        if session is not None:
            return f"{project.project.name} · worker {session}", "", _worker_how(project.talk.session(session))
        if project is self.manager:
            return "Manager", icons.organization, project.link.picture.how
        return project.project.name, "", project.link.picture.how

    def _tone_tab(self, key: str) -> None:
        """Its icon and tone say how its agent is; the manager's icon stays its own."""
        title, icon, how = self._tab_of(key)
        shape, tone = looks(how) if how else ("", None)
        wanted = (title, icon or (shape if tone else ""), tone or "normal")
        if self.layout.tabs.get(key) != wanted:
            self.layout.set_tab(key, *wanted)

    def _tooltip(self, key: str) -> str:
        project, session = self._chat_of(key)
        if key == _ALL_KEY or project is None:
            return "What you and the manager said, with your projects' answers"
        if project is self.manager:
            return "The manager: an agent that gives your projects' agents their work, and follows it"
        return str(project.project.folder) + (f": the agent of session {session}" if session is not None else "")

    def _retitle(self) -> None:
        """The dock asks for the titles again when its list changes; the tabs say how their agent is by themselves."""
        for key in self.chats.to_list():
            self._tone_tab(key)

    def _set_light(self, light: bool) -> None:
        self._light = light
        for page in self._pages.values():
            page.pictures.set_light(light)

    def _everyone(self) -> list[_Followed]:
        """Who can be written to."""
        return [self.manager, *self._followed.values()] if self.manager is not None else []

    # What the manager agent's desk needs

    def followed(self) -> list[_Followed]:
        return list(self._followed.values())

    def named(self, name: str) -> _Followed:
        return next(each for each in self._followed.values() if each.project.name == name)

    def is_waiting(self, project: _Followed) -> bool:
        return any(said.kind == "waiting" for said in self._pending(project))

    def report(self, project: _Followed, turn: int = 0) -> Report:
        """What its agent said at the end of `turn`, 0 for the last one that has something to read."""
        return report(self._chat.of(project.folder), turn)

    def sent_from_here(self, project: _Followed, text: str) -> bool:
        said = next((said for said in reversed(self._chat.of(project.folder)) if said.kind == "you"), None)
        return self._pending_as(project, cut(text)) is not None or (said is not None and bool(said.id) and said.text == cut(text))

    @staticmethod
    def asked_by(question: dict) -> str:
        return _asked(question)

    @property
    def is_closed(self) -> bool:
        return self._closed

    @property
    def is_leaving(self) -> bool:
        return self._stopping or self._closed

    def say_of_manager(self, words: str) -> None:
        self._say(self.manager, [("failed", words)])

    def _told_from_thread(self, link: Link, what: str, *more: object) -> None:
        self.post(functools.partial(self._told, link, what, *more))

    def _told(self, link: Link, what: str, *more: object) -> None:
        project = next((each for each in self._everyone() if each.link is link), None)
        if project is None:  # removed meanwhile
            if what == "unsent":
                self._not_sent(*more)
            return
        {
            "joined": project.talk.joined,
            "event": functools.partial(self._happened, project),
            "followed": project.talk.followed,
            "picture": functools.partial(self._pictured, project),
            "changed": functools.partial(self._changed, project),
            "ended": functools.partial(self._ended, project),
            "trouble": functools.partial(self._trouble, project),
            "sent": functools.partial(self._sent, project),
            "unsent": functools.partial(self._unsent, project),
            "taken": functools.partial(self._taken, project),
            "options": self._show_options,
            "unwoken": lambda: self.desk.news.back(WAKE),
        }[what](*more)

    def _happened(self, project: _Followed, session: int, event: object, past: bool) -> None:
        project.talk.add(session, event, past)
        if isinstance(event, TurnEnded):
            for page in self._pages.values():
                page.pictures.files_changed()
        if project is not self.manager:
            ours = not past and isinstance(event, Prompted) and self._pending_as(project, Prompt(cut(event.text), event.attached)) is not None
            self.desk.happened(project, session, event, ours, past)
        elif isinstance(event, Prompted) and not said_by_user(event.text) and not event.attached:
            self.desk.news.arrived(WAKE)
        elif isinstance(event, (OptionsChanged, SessionEnded)):
            self._show_options()
        if not past:
            self._tell_news(project)
            self._show_rows()
        if any(self._chat_of(key)[0] is project for key in self._pages):
            self._draw_soon()

    def _pictured(self, project: _Followed) -> None:
        project.answered &= {_key(each) for each in project.link.picture.questions}
        if project.link.picture.how == "not started" != project.how and project.work is not None:
            self._gone(project)
        changed, project.how = project.how != project.link.picture.how, project.link.picture.how
        if changed and project is self.manager:
            self._show_options()
        self._show_rows()
        self._show_question()
        self._tell_news(project)
        self._find_lost(project)
        self.desk.wake_soon()
        self._draw_soon()
        if self._stopping and not self._at_work():
            self._quit()

    def _tell_news(self, project: _Followed) -> None:
        chat = self._chat.of(project.folder)
        said = [(said.kind, said.text) for said in chat if said.kind in ("you", "agent", "failed")]
        on_its_way = [*project.sending.values(), *project.link.picture.waiting]
        sent = [cut(said.text) for said in chat if said.kind == "waiting" and said.text not in on_its_way]
        self._say(project, project.talk.news(project.link.picture.session, said, sent))
        if project is not self.manager:
            self.desk.told(project)

    def _say(self, project: _Followed, words: list[Words]) -> None:
        if not words:
            return
        given = []
        for kind, text in words:
            if kind == "you":
                project.changed = 0
            id, attached = (self._given(project, text), text.attached) if kind == "you" else ("", ())
            given.append(Said(project.folder, kind, str(text), id, attached=attached))
        self._chat.add(*given)
        self._draw_soon()

    def _not_saved(self, what: str, error: OSError) -> None:
        """On its writer's thread. It is still there while the window is."""
        self.post(lambda: setattr(self.status, "value", f"The {what} is not saved: {error}"))

    # The messages, until their agent has them

    def send(
        self, project: _Followed, text: str, if_it_asks: bool = False, urgent: bool = False, attached: Sequence[Attached] = ()
    ) -> None:
        """What the user, or the manager agent, says."""
        id = secrets.token_hex(8)
        project.sending[id] = text
        self._files = {id: files for id, files in self._files.items() if self._message(id) is not None}
        self._files[id] = list(attached)
        told = tuple(each.told for each in attached)
        self._chat.add(Said(project.folder, "waiting", text, id, attached=told))  # first: nothing is lost in silence
        more = {"attached": tuple(attached)} if attached else {}
        if project is self.manager:
            project.link.send(self.desk.news.take(text, id), id, **more)
        else:
            project.link.send(text, id, urgent=urgent, if_it_asks=if_it_asks, **more)
        self._draw_soon()

    def _sent(self, project: _Followed, id: str) -> None:
        project.sending.pop(id, None)
        self._draw_soon()

    def _unsent(self, project: _Followed, id: str, why: str) -> None:
        project.sending.pop(id, None)
        self._not_sent(id, why)
        self._tell_lost(project, why)
        self._want(project)
        self.status.value = f"Not sent to {project.project.name}: {why}"

    def _not_sent(self, id: str, why: str) -> None:
        said = self._message(id)
        self.desk.news.back(id)
        if said is not None:
            self._chat.replace(id, replace(said, kind="unsent", why=why))
            self._draw_soon()

    def _tell_lost(self, project: _Followed, why: str) -> None:
        if project is not self.manager:
            self.desk.lost(project, why)

    def _message(self, id: str) -> Said | None:
        return next((said for said in self._chat.entries() if id and said.id == id), None)

    def _pending(self, project: _Followed) -> list[Said]:
        """Messages its agent does not have."""
        return [said for said in self._chat.of(project.folder) if said.kind in ("waiting", "unsent")]

    def _given(self, project: _Followed, text: Prompt) -> str:
        """Its agent has it: it is said again where the conversation has it. One taken for lost may arrive too.
        Its id, "" when it was not sent from here."""
        found = self._pending_as(project, text)
        if found is None:
            return ""
        self.desk.news.arrived(found.id)
        self._chat.replace(found.id, None)
        self._files.pop(found.id, None)
        return found.id

    def _pending_as(self, project: _Followed, text: Prompt) -> Said | None:
        """Of two with the same words, or none, the one with the same files."""
        same = [said for said in self._pending(project) if cut(said.text) == text]
        same.sort(key=lambda said: said.attached != text.attached)
        return next((said for said in same if said.kind == "waiting"), None) or next(iter(same), None)

    def _find_lost(self, project: _Followed) -> None:
        """Those that nothing knows of any more. While the agent works, one may just have been given."""
        picture = project.link.picture
        if not picture.busy and picture.how not in ("starting", "not answering"):
            self._give_up(project, picture.waiting)

    def _give_up(self, project: _Followed, but: Collection[str] = ()) -> None:
        for said in self._pending(project):
            if said.kind == "waiting" and said.id not in project.sending and said.text not in but:
                self._not_sent(said.id, _LOST)
                self._tell_lost(project, _LOST)

    def _ended(self, project: _Followed) -> None:
        self._give_up(project)
        self._say(project, [("failed", "it ended unexpectedly")])
        if project.work is not None:
            self._gone(project)

    def _gone(self, project: _Followed) -> None:
        """With the work it was given here."""
        project.work = project.over = None
        self._tell_lost(project, "it ended before its turn did")

    def _taken(self, project: _Followed, text: str) -> None:
        said = next((said for said in reversed(self._pending(project)) if said.kind == "waiting" and said.text == text), None)
        if said is not None:
            self._not_sent(said.id, "taken back")
        elif project is self.manager and not text:
            self.desk.news.back(WAKE)

    def _message_link(self, target: str) -> bool:
        """What the user does with a message that is not sent, or waits. False for another link."""
        act, _colon, id = target.partition(":")
        said = self._message(id)
        if said is None:
            return False
        project = next((each for each in self._everyone() if each.folder == said.project), None)
        if act == "drop" and said.kind == "unsent":
            self._chat.replace(id, None)
        elif act == "take" and project is not None and said.kind == "waiting":
            project.link.take_back()
        elif act == "now" and project is not None and said.kind == "waiting":
            project.link.deliver_now()
        elif act == "again" and project is not None and said.kind == "unsent" and not self._lost_pictures(said):
            self._chat.replace(id, None)
            self.desk.user_wrote()
            self.send(project, said.text, attached=self._files_of(said))
        elif act in ("again", "edit") and project is not None and said.kind == "unsent":
            self._edit(project, said)
        self._draw()
        return True

    def _changed(self, project: _Followed, files: int) -> None:
        project.changed = files
        self._draw()

    def _trouble(self, project: _Followed, words: str) -> None:
        self._stopping = False
        project.answered.clear()  # the answer may be what did not go
        self.status.value = f"{project.project.name}: {words}"
        self._show_question()

    # The chat, or one conversation

    def _draw_soon(self) -> None:
        """An agent's words come one by one: a drawing for several."""
        left = self._draw_after - time.monotonic()
        if left <= 0:
            self._draw()
        elif self._draw_later is None:
            self._draw_later = threading.Timer(left, lambda: self.post(self._draw))
            self._draw_later.daemon = True
            self._draw_later.start()

    def _draw(self) -> None:
        if self._draw_later is not None:
            self._draw_later.cancel()
        begin = time.monotonic()
        for key, page in list(self._pages.items()):
            self._draw_page(key, page)
        self._draw_waiting()
        self._show_anew()
        end = time.monotonic()
        self._draw_later, self._draw_after = None, end + _pause(end - begin)

    def _draw_page(self, key: str, page: _Page) -> None:
        text = self._text(key)
        if text == page.text:
            return
        if page.text and key not in self.layout.shown:
            self.layout.add_news(key)  # a dot on its tab, till it is seen
        page.text = text
        page.document.set_text(text, markdown=prism.has_markdown)
        project = self._chat_of(key)[0]
        page.pictures.drawn(project.project.folder if project is not None else None)

    def _text(self, key: str | None = None) -> str:
        """That of the chat shown, or of `key`."""
        key = key or self.chat_shown.value or _ALL_KEY
        if self.manager is None:
            return _READING
        project, session = self._chat_of(key)
        about = {each.folder: self._about(each) for each in self._everyone()}
        if project is None and key != _ALL_KEY:
            return _GONE
        if project is None:
            return chat_markdown(self._chat.entries(), about) or (_NOTHING_YET if self._followed else _NO_PROJECT)
        if session is not None:
            return project.talk.session(session).transcript.markdown(self._tones)
        if project.talk.view is not None:
            return project.talk.view.transcript.markdown(self._tones)
        return chat_markdown(self._chat.of(project.folder), about) or "*Nothing said here yet: write below.*"

    def _draw_waiting(self) -> None:
        waiting = self._waiting_markdown()
        if waiting != self._waiting_shown:  # a drawing for each word would make its view begin again
            self._waiting_shown = waiting
            self.waiting_text.set_text(waiting, markdown=prism.has_markdown)
        self.waiting_show.value = bool(waiting)

    def _waiting_markdown(self) -> str:
        """The messages the agent of the project's conversation shown does not have yet; in the whole chat, they are in
        their place."""
        project, session = self._chat_of(self.chat_shown.value or _ALL_KEY)
        if self.manager is None or project is None or session is not None or project.talk.view is None:
            return ""
        return chat_markdown(self._pending(project), {each.folder: self._about(each) for each in self._everyone()})

    @staticmethod
    def _about(project: _Followed) -> _About:
        waiting = project.link.picture.waiting
        return _About(project.project.name, project.changed, project.sending.keys(), waiting[-1] if waiting else None, waiting[0] if waiting else None)

    def link_clicked(self, target: str, key: str | None = None) -> None:
        """In the chat of `key`, else the one shown. Only these do something: an agent can write a link too."""
        if not self._has_read() or self._message_link(target):
            return
        project, session = self._chat_of(key or self.chat_shown.value or _ALL_KEY)
        view = None if project is None else project.talk.session(session) if session is not None else project.talk.view
        named = next((each for each in self._followed.values() if target == f"{_CHANGES_LINK}{each.project.name}"), None)
        thought, call = target.removeprefix(THINKING_LINK), target.removeprefix(_DIFF_LINK)
        if named is not None:
            self._show_changes(named)
        elif view is not None and target.startswith(_DIFF_LINK) and view.diffs.get(call):
            self._show_diff(view.diffs[call][0].path, diff_text(view.diffs[call]))
        elif view is not None and target.startswith(THINKING_LINK) and thought.isdecimal():
            view.transcript.toggle_thought(int(thought))
            self._draw()
        elif view is not None and target.startswith(OUTPUT_LINK) and target.removeprefix(OUTPUT_LINK) in view.diffs:
            view.transcript.toggle_output(target.removeprefix(OUTPUT_LINK))
            self._draw()

    def _show_changes(self, project: _Followed) -> None:
        """The user's own edits are among them."""
        def read(future: Future[str]) -> None:
            if future.cancelled():
                return
            error = future.exception()
            if error is None:
                self.post(lambda: self._show_diff(f"Changes in {project.project.name}", future.result() or "No change"))
            else:
                self.post(lambda: self._trouble(project, str(error)))

        project.link.changes().add_done_callback(read)

    def _show_diff(self, title: str, text: str) -> None:
        self.diff_title.value = title
        self.diff_text.set_text(text)
        self.diff_popup.open = True

    # The questions

    def _show_question(self) -> None:
        waiting = [(project, each) for project in self._everyone() for each in project.questions()]
        shown_now = next((each for each in waiting if self._question == (each[0].project.folder, _key(each[1]))), None)
        project, question = shown_now or (waiting[0] if waiting else (None, None))
        now = (project.project.folder, _key(question)) if question is not None else None
        if now != self._question:
            self._question, self._question_since = now, time.monotonic()
        self.ask_has.value = question is not None
        if question is None:
            return
        more = f"  ({len(waiting) - 1} more)" if len(waiting) > 1 else ""
        asked = _ask_trust(project.folder) if question is _TRUSTED else _asked(question)
        line = _one_line(asked)
        self.ask_text.value = f"{"" if question is _TRUSTED else f"{project.project.name} asks: "}{line}{more}"
        self.ask_whole_has.value = line != asked
        if self.ask_whole.text != asked:
            self.ask_whole.set_text(asked)
        choices = _choices(question)
        for index, (button, show) in enumerate(self._ask):
            show.value = index < len(choices)
            button.text = choices[index][1] if index < len(choices) else ""

    def _answer(self, index: int) -> None:
        if self._question is None or time.monotonic() - self._question_since < self.settle:
            return
        folder, key = self._question
        project = next((each for each in self._everyone() if each.project.folder == folder), None)
        question = next((each for each in project.questions() if _key(each) == key), None) if project is not None else None
        if question is None or index >= len(_choices(question)):
            return
        if question is _TRUSTED:
            project.ask_trust = False
            if index == 0:
                project.link.trust()
            self._show_question()
            self._show_rows()
            return
        project.answered.add(key)
        project.link.answer(question, _choices(question)[index][0])
        self._show_question()

    def _edit(self, project: _Followed, said: Said) -> None:
        if self.prompt.value.strip() or self._attachments.attached:
            self.status.value = "Send or clear what you are writing first"
            return
        if lost := self._lost_pictures(said):
            self.status.value = f"{', '.join(lost)}: pasted before this window was closed, and not kept. Paste it again"
        self._attachments.restore(self._files_of(said))
        self._chat.replace(said.id, None)
        self.prompt.value = f"@{project.project.name} {said.text.removeprefix(BY_MANAGER)}"

    def _files_of(self, said: Said) -> list[Attached]:
        """What went with a message of this window, or of the one before it: then only what has a path."""
        return self._files.get(said.id) or [Attached(each.name, path=pathlib.Path(each.path)) for each in said.attached if each.path]

    def _lost_pictures(self, said: Said) -> list[str]:
        return [] if said.id in self._files else [each.name for each in said.attached if not each.path]

    def files_dropped(self, paths: list[str], _x: float, _y: float) -> None:
        """Anywhere on the window: they go with the next message, as those dropped on the prompt."""
        if not self._attachments.took_drop(paths):
            self._attachments.add_files([pathlib.Path(path) for path in paths])

    # The prompt

    def submit(self) -> None:
        if self._found:
            self._complete(self._match)
            return
        text = self.prompt.value
        attached = self._attachments.attached
        if not (text.strip() or attached) or not self._has_read():
            return
        if self._attachments.reading:
            self.status.value = "A picture is still being read: send it again in a moment"
            return
        try:
            name, message = addressed(text, [each.project.name for each in self._everyone()])
        except ValueError as error:
            self.status.value = str(error)
            return
        to = next((each for each in self._everyone() if each.project.name == name), None) or self._current() or self.manager
        if not message.strip() and not attached:
            self.status.value = f"Write something after @{name}"
        elif to is self.manager and not self._has_agent():
            self._ask_agent(submit_after=True)
        else:
            self.prompt.value = ""
            self.status.value = ""
            if to is self.manager and message.strip() in _ANEW_TYPED:
                self._start_over()
                return
            names = ", ".join(each.name for each in attached)
            self.desk.user_wrote(to if to is not self.manager else None, " ".join(filter(None, [message.strip(), names and f"(with {names})"])))
            self.send(to, message.strip(), attached=self._attachments.take())

    # The manager's agent

    def _has_agent(self) -> bool:
        """With one agent only there is nothing to ask."""
        if self._choice.agent not in [spec.name for spec in self._agents] and len(self._agents) == 1:
            self._use(self._agents[0].name)
        return self._choice.agent in [spec.name for spec in self._agents]

    def _ask_agent(self, submit_after: bool = False) -> None:
        self._submit_after = submit_after
        now = next((spec.title for spec in self._agents if spec.name == self._choice.agent), None)
        self.agent_choice.value = now or next((spec.title for spec in self._agents), None)
        self._offer_talks()
        self.agent_popup.open = True

    def _agent_in_popup(self) -> str | None:
        return next((spec.name for spec in self._agents if spec.title == self.agent_choice.value), None)

    def _offer_talks(self) -> None:
        """The conversations of the agent chosen: the first is the one it has, or would take up."""
        past = self.manager.link.past(self._agent_in_popup() or "")
        labels = distinct([past_label(each) for each in past])
        self._past = {label: each.conversation for label, each in zip(labels, past)}
        self.agent_talk.options = [*labels, NEW_SESSION]
        self.agent_talk.value = self.agent_talk.options[0]
        self.agent_talk_show.value = bool(past)

    def _agent_chosen(self) -> None:
        agent, talk = self._agent_in_popup(), self.agent_talk.value
        if agent is None:
            return
        self.agent_popup.open = False
        if talk == NEW_SESSION != self.agent_talk.options[0]:
            self._start_over(agent)
        elif talk != self.agent_talk.options[0]:
            self.manager.talk.another()
            self._use(agent, self._past[talk])
        elif agent != self._choice.agent:
            self._use(agent)
        if self._submit_after:
            self._submit_after = False
            self.submit()

    def _use(self, agent: str, conversation: str | None = None) -> None:
        self._choice.choose(agent)
        self.manager.link.use(agent, conversation)
        self._show_options()

    def _has_talked(self) -> bool:
        return self.manager.talk.view is not None or bool(self._chat.of(self.manager.folder))

    def _start_over(self, agent: str | None = None) -> None:
        """The manager forgets what was said, and its chat too. Its agent keeps the old conversation, to go back to."""
        if agent is None and not self._has_agent():
            self._ask_agent()
            return
        self.manager.talk.leave(self.manager.link.picture.session)
        self._chat.clear(self.manager.folder)
        self._use(agent or self._choice.agent, "")
        self.status.value = f"A new conversation begins with your next message. To go back to the old one: right click the manager, {ITS_AGENT}"
        self._show_rows()
        self._draw_soon()

    def _show_anew(self) -> None:
        self.anew_show.value = self.manager is not None and self._current() in (None, self.manager) and self._has_talked()

    # Its model and effort

    def _show_options(self) -> None:
        """Under the prompt, while what is written there goes to the manager."""
        options = self._options() if self.manager is not None and self._current() in (None, self.manager) else ()
        self._showing = True
        try:
            for name, category in _OPTIONS.items():
                option = own_option(options, category)
                field = getattr(self, name)
                if option is not None:
                    field.options = list(value_names(option))
                    if (now := current_name(option)) is not None:
                        field.value = now
                getattr(self, f"{name}_show").value = option is not None
        finally:
            self._showing = False
        self.no_model.value = "" if options else self._why_no_model()
        self.no_model_show.value = bool(self.no_model.value)

    def _why_no_model(self) -> str:
        if self.manager is None or self._current() not in (None, self.manager) or self.manager.link.picture.how != "not started":
            return ""
        title = next((spec.title for spec in self._agents if spec.name == self._choice.agent), None)
        if title is None:
            return f"The manager's model: right click it, {ITS_AGENT}"
        return f"Its model can be chosen once {title} has run here: only the agent knows its models"

    def _options(self) -> tuple[Option, ...]:
        """Those it has, else the last known ones."""
        view = self.manager.talk.view
        return (view.options if view is not None else ()) or self.manager.link.known_options()

    def _option_chosen(self, name: str, label: str | None) -> None:
        option = own_option(self._options(), _OPTIONS[name]) if self.manager is not None else None
        if self._showing or option is None or label not in value_names(option) or label == current_name(option):
            return
        self.manager.link.set_option(option.id, value_names(option)[label])

    # The names under the prompt

    def _typed(self, text: str) -> None:
        names = [each.project.name for each in self._everyone()]
        typing = text.startswith("@") and not any(character.isspace() for character in text) and text[1:] not in names
        self._found = rank(names, text[1:])[:_MOST_FOUND] if typing else []
        self.matches_show.value = bool(self._found)
        self._select_match(0)

    def _select_match(self, index: int) -> None:
        self._match = index
        self.matches.clear()
        self.matches.append([names_line(self._found, index)])

    def _match_clicked(self, target: str) -> None:
        index = target.removeprefix(_PICK_LINK)
        if index.isdecimal() and int(index) < len(self._found):
            self._complete(int(index))

    def _key(self, key: str) -> bool:
        index = moved(self._match, key, len(self._found))
        if index is not None:
            self._select_match(index)
        return index is not None

    def _complete(self, index: int) -> None:
        text = f"@{self._found[index]}"
        self.prompt.set_text(*completed(self.prompt.value, len(self.prompt.value), Match(text, text)))

    # The list's menu

    def menu_items(self) -> list:
        project = self._selected()
        if project is None:
            return self._whole_chat_items()
        if project is self.manager:
            picture = project.link.picture
            return [
                *([ANEW] if self._has_talked() else []),
                *([STOP_TURN] if picture.busy else []),
                *([{"text": AUTO, "checked": picture.auto}] if picture.session is not None else []),
                ITS_AGENT,
            ]
        how, items = project.link.picture.how, [OPEN]
        if how == "not trusted":
            items.append(TRUST)
        if how in _AT_WORK:
            items.append(CHANGES)
        if how in ("working", "asks you"):
            items.append(STOP_TURN)
        if project.link.picture.session is not None:
            items += [{"text": AUTO, "checked": project.link.picture.auto}, AGAIN]
        items.append("-")
        return [*items, *([STOP] if how in _AT_WORK else []), REMOVE]

    def _whole_chat_items(self) -> list:
        return [CLEAR] if self.manager is not None and self._chat.entries() else []

    def _chat_menu_items(self) -> list:
        """On the words of the chat shown."""
        page = self._shown_page()
        if page is None:
            return []
        of_chat = self._whole_chat_items() if self.chat_shown.value == _ALL_KEY else []
        if self.manager is not None and self._current() is self.manager and self._has_talked():
            of_chat = [ANEW]
        return [*page.pictures.menu_items(), *of_chat]

    def _chat_menu_choice(self, label: str) -> None:
        if label == CLEAR:
            self._clear()
        elif label == ANEW:
            self._start_over()
        elif (page := self._shown_page()) is not None:
            page.pictures.picked(label)

    def _clear(self) -> None:
        """Each agent keeps its conversation, in its own chat."""
        self._chat.clear()
        self._draw_soon()

    def menu_choice(self, label: str) -> None:
        if label in (CLEAR, ANEW):
            self._clear() if label == CLEAR else self._start_over()
            return
        project = self._selected()
        if project is None:
            return
        link, name = project.link, project.project.name
        if label == OPEN:
            self.status.value = f"Opening {name}…"
            link.show()
        elif label == ITS_AGENT:
            self._ask_agent()
        elif label == TRUST:  # asked with the folder's path, which the list does not show
            self._question, self._question_since = (project.project.folder, _key(_TRUSTED)), time.monotonic()
            self._want(project)
        elif label == CHANGES:
            self._show_changes(project)
        elif label == STOP_TURN:
            if project is self.manager:
                self.desk.news.hold()
            link.stop_turn()
        elif label == AUTO:
            link.set_auto(not link.picture.auto)
        elif label == AGAIN:
            link.follow_again()
        elif label == STOP:
            link.stop()
        elif label == REMOVE:
            goes_on = link.picture.how in _AT_WORK
            for said in self._pending(project):
                if said.kind == "waiting":
                    self._chat.replace(said.id, replace(said, kind="you"))
            self._projects.remove(project.project.folder)
            self.status.value = f"{name} works on in the background: the start window can stop it" if goes_on else ""
            self._list_changed()

    def _ask_add(self) -> None:
        if not self._has_read():
            return
        self._offer([])
        self.add_popup.open = True
        self._read_aside(lambda: [folder.resolve() for folder in self._recent.folders()], self._offer_recent)

    def _offer_recent(self, folders: list[pathlib.Path]) -> None:
        """After one picked meanwhile."""
        others = [folder for folder in folders if folder not in self._followed]
        self._offer(list(dict.fromkeys([*self._folders.values(), *others])))

    def _read_aside[T](self, read: Callable[[], T], then: Callable[[T], None]) -> None:
        """A folder may be on a disk that does not answer: neither the window nor its end waits for it."""
        def run() -> None:
            try:
                found = read()
            except OSError:
                _LOGGER.info("a folder could not be read", exc_info=True)
                return
            self.post(lambda: then(found))

        threading.Thread(target=run, name="candide-manager-reads", daemon=True).start()

    def _offer(self, folders: list[pathlib.Path]) -> None:
        self._folders = {shown(folder): folder for folder in folders}
        self.add_folder.options = list(self._folders)
        if self._folders:
            self.add_folder.value = next(iter(self._folders))
        self._folder_chosen(self.add_folder.value)

    def _folder_picked(self, paths: list[str], error: str) -> None:
        if error:
            self.status.value = error
        elif paths:
            self._read_aside(pathlib.Path(paths[0]).resolve, self._offer_first)

    def _offer_first(self, picked: pathlib.Path) -> None:
        self._offer([picked, *(folder for folder in self._folders.values() if folder != picked)])

    def _folder_chosen(self, label: str | None) -> None:
        """The agent used there last, else the one chosen now, else the first."""
        folder = self._folders.get(label)
        self.add_agent.value = now = self.add_agent.value or next((spec.title for spec in self._agents), None)
        if folder is not None:
            self._read_aside(
                lambda: History(folder / ".candide" / "agents.kept").entries(), functools.partial(self._used_there, label, now)
            )

    def _used_there(self, label: str, before: str | None, past: list[Past]) -> None:
        """Unless the user chose something meanwhile."""
        titles = {spec.name: spec.title for spec in self._agents}
        used = next((titles[each.agent] for each in past if each.agent in titles), None)
        if used is not None and self.add_folder.value == label and self.add_agent.value == before:
            self.add_agent.value = used

    def _add(self) -> None:
        folder = self._folders.get(self.add_folder.value)
        agent = next((spec.name for spec in self._agents if spec.title == self.add_agent.value), None)
        if folder is None or agent is None:
            return
        self.add_popup.open = False
        self.add_project(folder, agent)

    def add_project(self, folder: pathlib.Path, agent: str) -> None:
        """`folder` is its own whole path: nothing is read from a disk here."""
        self._projects.add(folder, agent)
        self._list_changed()
        self._want(next(each for each in self._followed.values() if each.project.folder == folder))

    def _want(self, project: _Followed) -> None:
        """The user wants it to work: it cannot in a folder they do not trust."""
        project.ask_trust = True
        self._show_question()

    def agents(self) -> dict[str, str]:
        """Their titles by name, the manager's own first."""
        return {spec.name: spec.title for spec in sorted(self._agents, key=lambda spec: spec.name != self._choice.agent)}

    # Leaving

    def _at_work(self) -> list[_Followed]:
        return [each for each in self._followed.values() if each.link.picture.how in _AT_WORK]

    def may_close(self) -> bool:
        """False, and a question, when projects are at work."""
        names = [each.project.name for each in self._at_work()]
        if not names:
            return True
        one = len(names) == 1
        self.leave_go.text = "Leave it at work" if one else "Leave them at work"
        self.leave_stop.text = "Stop it" if one else "Stop them"
        self.leave_text.value = (
            f"{', '.join(names)} {'is' if one else 'are'} at work in the background, and can go on without this window."
            + (" The manager is at work too, and stops with it." if self.manager.link.picture.busy else "")
        )
        self.leave_popup.open = True
        return False

    def _stop_all(self) -> None:
        self._stopping = True
        self.leave_popup.open = False
        self.manager.link.stop_turn()  # else it might start one again
        for project in self._at_work():
            self.status.value = f"Stopping {project.project.name}…"
            project.link.stop()

    def close(self) -> None:
        """The projects go on."""
        self._closed = True
        if self._draw_later is not None:
            self._draw_later.cancel()
        self.desk.close()
        for page in self._pages.values():
            page.pictures.stop()
        for link in [each.link for each in self._everyone()] or self._made:
            link.close()
        until = time.monotonic() + _LAST_WRITE_SECONDS
        if not all([saver.close(max(0.0, until - time.monotonic())) for saver in self._savers]):
            _LOGGER.warning("the last changes of the manager's window are not saved")
