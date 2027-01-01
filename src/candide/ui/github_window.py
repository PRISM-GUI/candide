"""The window's GitHub side: the panel listing issues or pull requests, a tab per opened one with
its comments, and the form for a new issue. Reads and sets the window's gh_* fields; gh runs on
a worker of its own, so a slow network never holds git."""

from __future__ import annotations

import concurrent.futures
import functools
import threading
import textwrap
from collections.abc import Callable
from dataclasses import dataclass

import prism

from candide.agents.issue_prompt import Said, Task, issue_task, pull_task
from candide.core.page_drawings import with_drawings
from candide.plugins.git import Git
from candide.plugins.github import GitHub
from candide.plugins.github_model import (
    MARKS, Issue, LineComment, PullRequest, Release, Run, Thread, Line, issue_line, pr_line, quotes_apart, release_line, run_line, visible,
)
from candide.plugins.github_news import Seen, news_between
from candide.ui import panel_icons
from candide.ui.ci_window import CiSide
from candide.ui.clipboard import copy_text
from candide.ui.git_view import check_look
from candide.ui.meson_panel import Items
from candide.ui.pull_review_window import PullReviewSide
from candide.ui.page_links import open_web
from candide.ui.release_window import ReleaseSide

ISSUES, PULLS, RUNS, RELEASES = KINDS = ("Issues", "Pull requests", "CI runs", "Releases")
_TABS = ("Issues", "PRs", "CI", "Releases")  # short: a side panel is narrow
_KIND = {ISSUES: "issue", PULLS: "pr"}
_PREFIX = "github:"
_LINE = {ISSUES: issue_line, PULLS: pr_line, RUNS: run_line, RELEASES: release_line}


def is_github_key(key: str) -> bool:
    return key.startswith(_PREFIX)


def thread_key(kind: str, number: int) -> str:
    return f"{_PREFIX}{kind}:{number}"


def thread_title(key: str) -> str:
    return "#" + key.rpartition(":")[2]


def thread_markdown(thread: Thread, drawn: Callable[[str], str] = str) -> str:
    """`drawn`: what each one's words go through."""
    about = [thread.state.lower(), f"by {thread.author}", *thread.labels]
    passing = sum(state == "passing" for _name, state in thread.checks)
    checks = [f"- {MARKS.get(state, '')} {name}" for name, state in thread.checks if state != "passing"]
    checks += [f"- ✓ {passing} passing"] if passing else []
    parts = [
        f"# {thread.title}",
        " · ".join(about),
        drawn(visible(thread.body)) or "*No description.*",
        *(["**Checks**\n\n" + "\n".join(checks)] if checks else []),
        *(f"---\n\n**{c.author}**, {c.when}\n\n{drawn(visible(c.body))}" for c in thread.comments),
    ]
    return "\n\n".join(parts)


def _drawn(words: str) -> str:
    return with_drawings(words, theirs=True)


def is_mine(entry: Issue | PullRequest, login: str) -> bool:
    return login in (entry.author, *getattr(entry, "assignees", ()))


class GitHubRows(Items):
    """A PRISM TreeSource of the shown list."""

    def __init__(self) -> None:
        super().__init__()
        self._lines: list[Line] = []

    def show_lines(self, lines: list[Line], actions: list[Callable[[], None]]) -> None:
        self._lines = lines
        self.show([line.text for line in lines], actions)

    def note(self, node: int) -> str:
        return self._lines[node].note

    def icon(self, node: int) -> str | None:
        return check_look(self._lines[node].state)[0]

    def tone(self, node: int) -> str | None:
        return check_look(self._lines[node].state)[1]


_LOOK_SECONDS = 300  # between two looks at GitHub nobody asked for
_LOOK_SOON_SECONDS = 60  # while a CI run goes on


@dataclass(frozen=True)
class _Read:
    login: str
    entries: dict[str, list]
    problems: dict[str, str]  # why a list could not be read: a fork has no issues, say
    newest: str  # the default branch's last commit, when it is not here yet; else ""


@dataclass
class _Tab:
    """An opened issue or pull request: its text, its comment box and its buttons."""

    document: object
    comment: object
    send: object
    browser: object
    refresh: object
    act: object  # "Give to an agent…" for an issue, "Check out" for a pull request
    review: object  # a pull request's "Review…"
    thread: Thread | None = None


GIVE = "Give to an agent…"
# What a pull request's right-click item does, by its label: (the side, its number).
_PULL_MENU = {
    "Open": lambda s, number: s.open("pr", number),
    "Review…": lambda s, number: s.pulls.start(number),
    "Check out": lambda s, number: s.w._git.check_out(number),
    GIVE: lambda s, number: s._give_pull(number),
    "Open in browser": lambda s, number: s._with_link(number, open_web),
    "Copy link": lambda s, number: s._with_link(number, copy_text),
}


class NotReady(RuntimeError):
    """gh is missing or logged out: Set Up Tools helps with both."""


class GitHubSide:
    def __init__(self, window, github: GitHub, pulls: PullReviewSide, *, give: Callable[[Task], None] | None):
        """`give` starts an agent on an issue or a failed CI run; None without agents."""
        self.w = window
        self._github = github
        self._give = give
        self._entries: dict[str, list[Issue] | list[PullRequest] | list[Run] | list[Release]] = {kind: [] for kind in KINDS}
        self._unseen = None  # a document no tab shows, to read a pull request's text with
        self._menu_pull: int | None = None  # the pull request the menu was opened on
        self._shown: list = []  # of the entries, those in the list now
        self._problems: dict[str, str] = {}
        self._seen: dict[str, list] = {}  # each list as it was read last, once it could be
        self._told_commit = ""
        self._stopping = threading.Event()
        self._login = ""
        self._tabs: dict[str, _Tab] = {}
        self._made: dict[str, _Tab] = {}  # a closed tab's fields, for when it is opened again
        self._worker = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="candide-github")
        self._stopped = False
        self.ci = CiSide(window, github, self._submit, open_web, give)
        self.releases = ReleaseSide(
            window, github, self._submit, open_web,
            lambda tag: [run for run in self._entries[RUNS] if run.branch == tag],
        )
        self.pulls = pulls
        window.core.panels.add("github", "GitHub", self.build_panel, area="right", icon=panel_icons.GITHUB)
        window.gh_kind.observe(lambda _kind: self._show())
        window.gh_mine.observe(lambda _on: self._show())
        window.gh_refresh.observe(lambda _clicks: self.refresh())
        window.gh_new.observe(lambda _clicks: self.new_issue())
        window.gh_new_pull.observe(lambda _clicks: self.new_pull())
        window.gh_menu.on_open(self._menu)
        window.gh_menu.on_choice(self._menu_chosen)
        window.gh_create.observe(lambda _clicks: self._create())
        window.gh_cancel.observe(lambda _clicks: setattr(window.gh_popup, "open", False))
        window.gh_rows.observe_activate(window.gh_rows_source.activate)

    def new_issue(self) -> None:
        self.w.gh_popup.open = True

    def new_pull(self) -> None:
        self.w._git.new_pull_request(self._github)

    def actions(self) -> list[tuple[str, Callable[[], None]]]:
        """What its buttons do, for the palette."""
        return [("GitHub: New Pull Request…", self.new_pull), ("GitHub: New Issue…", self.new_issue)]

    def start(self) -> None:
        """Reads the lists, then again from time to time for what is new."""
        self.refresh()
        threading.Thread(target=self._look, name="candide-github-look", daemon=True).start()

    def _look(self) -> None:
        while not self._stopping.wait(self._pause()):
            self.w._post(lambda: self._submit(self._read, then=self._looked, unasked=True))

    def _pause(self) -> float:
        waits = any(run.state == "pending" for run in self._entries[RUNS])
        return _LOOK_SOON_SECONDS if waits else _LOOK_SECONDS

    def stop(self) -> None:
        self._stopped = True
        self._stopping.set()
        self._worker.shutdown(wait=False, cancel_futures=True)

    def build_panel(self, vb) -> None:
        vb.tabs(self.w.gh_kind, [(title, functools.partial(self._build_list, kind)) for title, kind in zip(_TABS, KINDS)])

    def _build_list(self, kind: str, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(
                    lambda: (
                        vb.visible_if(w.gh_ready, lambda: vb.widget(w.gh_mine)) if kind in _KIND else None,
                        vb.spacer(),
                        vb.widget(w.gh_refresh),
                        vb.visible_if(w.gh_ready, lambda: vb.widget(w.gh_new)) if kind == ISSUES else None,
                        vb.visible_if(w.gh_ready, lambda: vb.widget(w.gh_new_pull)) if kind == PULLS else None,
                    )
                ),
                vb.visible_if(w.gh_note_show, lambda: vb.widget(w.gh_note)),
                vb.visible_if(w.gh_not_ready, lambda: vb.hstack(lambda: (vb.widget(w.gh_setup), vb.spacer()))),
                vb.visible_if(w.gh_ready, lambda: (vb.tree(w.gh_rows, detail=False, filter=True), vb.context_menu(w.gh_menu))),
            )
        )

    def build_new(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.form(
                    lambda: (
                        vb.form_row("Title", w.gh_title),
                        vb.form_row("Description", w.gh_body),
                    )
                ),
                vb.hstack(
                    lambda: (vb.spacer(), vb.widget(w.gh_cancel), vb.widget(w.gh_create))
                ),
            )
        )

    def refresh(self) -> None:
        self._note("Reading…")
        self._submit(self._read, then=self._read_done)

    def _read(self) -> _Read:
        problem = self._github.problem()
        if problem is not None:
            raise NotReady(problem)
        login = self._login or self._github.login()
        entries: dict[str, list] = {}
        problems: dict[str, str] = {}
        for kind, read in (
            (ISSUES, self._github.issues),
            (PULLS, self._github.pull_requests),
            (RUNS, self._github.runs),
            (RELEASES, self._github.releases),
        ):
            try:
                entries[kind] = read()
            except RuntimeError as error:
                entries[kind], problems[kind] = [], str(error)
            except ValueError as error:  # not the JSON it should be: the other lists still show
                entries[kind], problems[kind] = [], f"GitHub's answer could not be read: {error}"
        return _Read(login, entries, problems, self._not_here())

    def _not_here(self) -> str:
        try:
            newest = self._github.newest_commit()
        except RuntimeError:  # an empty repository
            return ""
        return "" if Git(self._github.root).has_commit(newest) else newest

    def _read_done(self, future) -> None:
        try:
            read = future.result()
        except (RuntimeError, OSError) as error:
            self._note(str(error))
            self._ready(not isinstance(error, NotReady))
            return
        self._ready(True)
        self._take(read)
        self._show()

    def _ready(self, ready: bool) -> None:
        self.w.gh_ready.value, self.w.gh_not_ready.value = ready, not ready

    def _looked(self, future) -> None:
        """Nobody asked: a failure (no network) is not said, and unchanged lists stay as they are."""
        try:
            read = future.result()
        except (RuntimeError, OSError):
            return
        same = (read.entries, read.problems) == (self._entries, self._problems)
        self._take(read)
        if not same:
            self._show()

    def _take(self, read: _Read) -> None:
        self._login, self._entries, self._problems = read.login, read.entries, read.problems
        known = {kind: entries for kind, entries in read.entries.items() if kind not in read.problems}
        before = {**known, **self._seen}  # a list read for the first time has no news
        self._seen.update(known)
        for news in news_between(_seen(before), _seen(self._seen), read.login):
            if news.marks:
                self.w._news.mark("github", f"{news.title}: {news.text}")
            self.w._news.tell("github", "github", news.title, news.text)
        if read.newest and read.newest != self._told_commit:
            self._told_commit = read.newest
            self.w.status.value = "GitHub has commits you do not have yet"
            self.w._news.mark("git", self.w.status.value)

    def titles(self) -> dict[int, str]:
        """Of the open issues and pull requests, by number."""
        return {entry.number: entry.title for kind in (ISSUES, PULLS) for entry in self._entries[kind]}

    def _note(self, text: str) -> None:
        self.w.gh_note.value = text
        self.w.gh_note_show.value = bool(text)

    def _show(self) -> None:
        kind = KINDS[self.w.gh_kind.value]
        self._note(self._problems.get(kind, ""))
        mine_only = self.w.gh_mine.value and kind in _KIND
        entries = [e for e in self._entries[kind] if not mine_only or is_mine(e, self._login)]
        self._shown = entries
        self.w.gh_rows_source.show_lines(
            [_LINE[kind](entry) for entry in entries], [self._opener(kind, entry) for entry in entries]
        )
        self.w.gh_rows.refresh()

    def _pull_selected(self) -> int | None:
        row = self.w.gh_rows.selected
        if KINDS[self.w.gh_kind.value] != PULLS or row is None or row >= len(self._shown):
            return None
        return self._shown[row].number

    def _menu(self) -> list[str] | None:
        self._menu_pull = self._pull_selected()  # the list may be read again while the menu is open
        there = [label for label in _PULL_MENU if label != GIVE or self._give is not None]
        return None if self._menu_pull is None else there

    def _menu_chosen(self, label: str) -> None:
        if self._menu_pull is not None and label in _PULL_MENU:
            _PULL_MENU[label](self, self._menu_pull)

    def _with_link(self, number: int, use: Callable[[str], object]) -> None:
        link = self._github.pr_link(number)
        if link:
            use(link)

    def _opener(self, kind: str, entry) -> Callable[[], None]:
        if kind == RUNS:
            return functools.partial(self.ci.open, entry)
        if kind == RELEASES:
            return functools.partial(self.releases.open, entry.tag)
        return functools.partial(self.open, _KIND[kind], entry.number)

    # The tabs

    def open(self, kind: str, number: int) -> None:
        key = thread_key(kind, number)
        self._tab(key)
        self.w._open_tool_tab(key)
        self._read_thread(key)

    def build_tab(self, vb, key: str) -> None:
        tab = self._tab(key)
        is_pull = key.startswith(f"{_PREFIX}pr:")
        vb.vstack(
            lambda: (
                vb.hstack(
                    lambda: (
                        vb.widget(tab.review) if is_pull else None,
                        vb.widget(tab.act) if is_pull or self._give else None,
                        vb.widget(tab.browser),
                        vb.widget(tab.refresh),
                        vb.spacer(),
                    )
                ),
                vb.text_view(tab.document),
                vb.widget(tab.comment),
                vb.hstack(lambda: (vb.spacer(), vb.widget(tab.send))),
            )
        )

    def tabs_closed(self, names: set[str]) -> set[str]:
        """Forgets the tabs just closed; what is left are the other tabs."""
        for key in [key for key in self._tabs if key not in names]:
            del self._tabs[key]
        names = self.ci.tabs_closed({name for name in names if not is_github_key(name)})
        return self.releases.tabs_closed(names)

    def _tab(self, key: str) -> _Tab:
        if key not in self._tabs:
            self._tabs[key] = self._made[key] = self._made.get(key) or self._make_tab(key)
        return self._tabs[key]

    def _make_tab(self, key: str) -> _Tab:
        name = "gh_" + key.removeprefix(_PREFIX).replace(":", "_")
        is_pull = key.startswith(f"{_PREFIX}pr:")
        make = lambda what, field: self.w.new_field(field, f"{name}_{what}")
        tab = _Tab(
            self.w.new_document("Reading…"),
            make("comment", prism.text_area("", rows=4, placeholder="Write a comment")),
            make("send", prism.button("Comment")),
            make("browser", prism.button("Open in browser", primary=False)),
            make("refresh", prism.button("Refresh", primary=False)),
            make("act", prism.button("Check out" if is_pull else GIVE, primary=False)),
            make("review", prism.button("Review…", primary=False)),
        )
        number = int(key.rpartition(":")[2])
        tab.review.observe(lambda _clicks: self.pulls.start(number))
        tab.document.set_link_click(lambda target: self.w.open_drawing(target, thread_title(key)) or open_web(target))
        tab.send.observe(lambda _clicks: self._send_comment(key))
        tab.browser.observe(lambda _clicks: open_web(tab.thread.url if tab.thread else ""))
        tab.refresh.observe(lambda _clicks: self._read_thread(key))
        tab.act.observe(lambda _clicks: self._act(tab))
        return tab

    def _read_thread(self, key: str) -> None:
        _prefix, kind, number = key.split(":")
        self._submit(
            self._github.thread, kind, int(number), then=lambda done: self._show_thread(key, done)
        )

    def _show_thread(self, key: str, future) -> None:
        tab = self._tabs.get(key)
        if tab is None:
            return  # closed meanwhile
        try:
            tab.thread = future.result()
        except (RuntimeError, OSError) as error:
            self.w.status.value = f"gh: {error}"
            if tab.thread is None:
                tab.document.set_text(f"Could not read it: {error}")
            return
        text = thread_markdown(tab.thread, _drawn)
        tab.document.set_text(text, markdown=prism.has_markdown)
        self.w._page_pictures.show_said(key, tab.document, tab.document.images())

    def _act(self, tab: _Tab) -> None:
        if tab.thread is None:
            return
        if tab.thread.kind == "pr":
            self.w._git.check_out(tab.thread.number)
        elif self._give is not None:
            self._give(issue_task(tab.thread, self._as_shown(thread_markdown(tab.thread))))

    def _give_pull(self, number: int) -> None:
        def read() -> tuple[Thread, list[LineComment]]:
            return self._github.thread("pr", number), self._github.line_comments(self._github.pull_commits(number).repository, number)

        def give(future) -> None:
            try:
                pull, on_lines = future.result()
            except (RuntimeError, OSError) as error:
                self.w.status.value = f"gh: {error}"
                return
            self.w.status.value = ""
            self._give(pull_task(pull, self._said_in(pull, on_lines)))

        self.w.status.value = f"Reading pull request #{number}…"
        self._submit(read, then=give)

    def _said_in(self, pull: Thread, on_lines: list[LineComment]) -> list[Said]:
        shown = self._with_quotes
        return [
            Said(pull.author, "", self._as_shown(f"# {pull.title}\n\n{visible(pull.body)}"), "the whole, as its author"),
            *(Said(each.author, each.association, shown(visible(each.body))) for each in pull.comments),
            *(
                Said(each.author, each.association, shown(visible(each.body)), f"{each.path!r}, line {each.line}")
                for each in on_lines
                if each.line is not None  # else on a version since replaced
            ),
        ]

    def _with_quotes(self, markdown: str) -> str:
        """As shown, where what somebody else is quoted for still begins with ">"."""
        return "\n".join(
            textwrap.indent(self._as_shown(text), "> " if quote else "", lambda _line: True)
            for quote, text in quotes_apart(markdown)
        )

    def _as_shown(self, markdown: str) -> str:
        """What Markdown hides from the user must not reach an agent."""
        self._unseen = self._unseen or self.w.new_document("")
        self._unseen.set_text(markdown, markdown=prism.has_markdown)
        return self._unseen.text

    def _send_comment(self, key: str) -> None:
        tab = self._tabs[key]
        body = tab.comment.value
        if not body.strip():
            self.w.status.value = "Write a comment first"
            return

        def sent(future) -> None:
            if self._succeeded(future):
                if tab.comment.value == body:  # else more was typed meanwhile
                    tab.comment.value = ""
                self._read_thread(key)

        _prefix, kind, number = key.split(":")
        self.w.status.value = "Sending the comment…"
        self._submit(self._github.comment, kind, int(number), body, then=sent)

    def _create(self) -> None:
        w = self.w
        title = w.gh_title.value.strip()
        if not title:
            w.status.value = "Write a title first"
            return
        w.gh_popup.open = False
        w.status.value = "Creating the issue…"
        self._submit(self._github.create_issue, title, w.gh_body.value, then=self._created)

    def _created(self, future) -> None:
        if self._succeeded(future):
            self.w.gh_title.value = self.w.gh_body.value = ""
            self.refresh()
        else:
            self.w.gh_popup.open = True  # with what was typed

    def _succeeded(self, future) -> bool:
        try:
            ok, output = future.result()
        except OSError as error:
            ok, output = False, str(error)
        lines = output.strip().splitlines()
        self.w.status.value = lines[-1] if lines else ("Done" if ok else "gh failed")
        return ok

    def _submit(self, call, *args, then, unasked: bool = False) -> None:
        """`unasked`: a look now and then, which shows no ring."""
        if self._stopped:
            return
        future = self._worker.submit(call, *args)
        future.add_done_callback(
            lambda done: None if done.cancelled() else self.w._post(lambda: then(done))
        )
        if not unasked:
            self.w._rings.follow("github", future)




def _seen(lists: dict[str, list]) -> Seen:
    return Seen(lists.get(ISSUES, []), lists.get(PULLS, []), lists.get(RUNS, []))
