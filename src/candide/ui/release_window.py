"""A tab per release opened from the GitHub panel: its notes, its files and its tag's CI runs."""

from __future__ import annotations

import functools
from collections.abc import Callable
from dataclasses import dataclass

import prism

from candide.core.page_drawings import with_drawings
from candide.plugins.github import GitHub
from candide.plugins.github_model import MARKS, Release, Run, visible
from candide.ui.late_fields import late_field

_PREFIX = "release:"


def is_release_key(key: str) -> bool:
    return key.startswith(_PREFIX)


def release_title(key: str) -> str:
    return key.removeprefix(_PREFIX)


def release_markdown(release: Release, runs: list[Run]) -> str:
    about = f"{release.tag} · {release.when or 'not published'}{' · draft' if release.draft else ''}"
    files = [
        f"- {file.name}: {file.size / 1e6:.1f} MB, {file.downloads} download{'s' if file.downloads != 1 else ''}"
        for file in release.files
    ]
    ran = [f"- {MARKS.get(run.state, '–')} [{run.workflow}]({run.url})" for run in runs]
    return "\n\n".join(
        [
            f"# {release.name or release.tag}",
            about,
            with_drawings(visible(release.body), theirs=True) or "*No notes.*",
            *(["**Files**\n\n" + "\n".join(files)] if files else []),
            *(["**CI runs of the tag**\n\n" + "\n".join(ran)] if ran else []),
        ]
    )


@dataclass
class _Tab:
    document: object
    browser: object
    refresh: object
    url: str = ""


class ReleaseSide:
    def __init__(
        self,
        window,
        github: GitHub,
        submit: Callable,
        open_web: Callable[[str], None],
        runs_of: Callable[[str], list[Run]],
    ):
        """`submit(call, *args, then=)` runs gh work, then `then(future)` here; `runs_of(tag)`: the
        runs already listed for a tag."""
        self.w = window
        self._github, self._submit, self._open_web, self._runs_of = github, submit, open_web, runs_of
        self._tabs: dict[str, _Tab] = {}
        self._made: dict[str, _Tab] = {}  # a closed tab's fields, for when it is opened again

    def open(self, tag: str) -> None:
        key = _PREFIX + tag
        self._tabs[key] = self._made[key] = self._made.get(key) or self._make_tab(key)
        self.w._open_tool_tab(key)
        self._read(key)

    def build_tab(self, vb, key: str) -> None:
        tab = self._tabs[key]
        vb.vstack(
            lambda: (
                vb.hstack(lambda: (vb.widget(tab.browser), vb.widget(tab.refresh), vb.spacer())),
                vb.text_view(tab.document),
            )
        )

    def tabs_closed(self, names: set[str]) -> set[str]:
        for key in [key for key in self._tabs if key not in names]:
            del self._tabs[key]
        return {name for name in names if not is_release_key(name)}

    def _make_tab(self, key: str) -> _Tab:
        make = lambda what, text: late_field(
            self.w, prism.button(text, primary=False), f"release_{len(self._made)}_{what}"
        )
        tab = _Tab(self.w.new_document("Reading…"), make("browser", "Open in browser"), make("refresh", "Refresh"))
        tab.document.set_link_click(lambda target: self.w.open_drawing(target, release_title(key)) or self._open_web(target))
        tab.browser.observe(lambda _clicks: self._open_web(tab.url))
        tab.refresh.observe(lambda _clicks: self._read(key))
        return tab

    def _read(self, key: str) -> None:
        self._submit(self._github.release, release_title(key), then=functools.partial(self._show, key))

    def _show(self, key: str, future) -> None:
        tab = self._tabs.get(key)
        if tab is None:
            return  # closed meanwhile
        try:
            release = future.result()
        except (RuntimeError, OSError) as error:
            self.w.status.value = f"gh: {error}"
            return
        tab.url = release.url
        text = release_markdown(release, self._runs_of(release.tag))
        tab.document.set_text(text, markdown=prism.has_markdown)
        self.w._page_pictures.show_said(key, tab.document, tab.document.images())
