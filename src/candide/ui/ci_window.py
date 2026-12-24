"""A tab per CI run opened from the GitHub panel: the log of each failed job up to its error, then
the jobs and the errors, with links to the files. Its errors on files that are here as they were for that run join
the Problems panel until the tab closes."""

from __future__ import annotations

import functools
from collections.abc import Callable
from dataclasses import dataclass

import prism

from candide.agents.issue_prompt import Task, run_task
from candide.core.facts import Fact
from candide.plugins.ci_log import SOURCE, diagnostics, failure_lines
from candide.plugins.compiler_column import CompiledSources
from candide.plugins.git import Git
from candide.plugins.github import GitHub
from candide.plugins.github_model import MARKS, Job, Run
from candide.ui.console_log import ConsoleLog
from candide.ui.late_fields import late_field

_PREFIX = "ci:"
_SHOWN_LINES = 1500  # of a job's log, before its failure; a whole one is often thousands
_TONES = {"failing": "error", "pending": "warning", "": "muted"}
_ORDER = {"failing": 0, "pending": 1, "": 2, "passing": 3}


def is_run_key(key: str) -> bool:
    return key.startswith(_PREFIX)


def run_title(key: str) -> str:
    return "Run: " + key.split(":", 2)[2]


@dataclass
class _Tab:
    run: Run
    document: object
    log: ConsoleLog
    fix: object
    rerun: object
    browser: object
    refresh: object


@dataclass(frozen=True)
class _Read:
    """What a run's tab shows, read off the window's thread."""

    rows: list[tuple[str, str]]  # (text, tone)
    facts: dict[str, list[Fact]]


class CiSide:
    def __init__(self, window, github: GitHub, submit: Callable, open_web: Callable[[str], None], give: Callable[[Task], None] | None = None):
        """`submit(call, *args, then=)` runs gh and git work, then `then(future)` here; `give` starts an
        agent on a failed run."""
        self.w = window
        self._github, self._submit, self._open_web = github, submit, open_web
        self._give = give
        self._tabs: dict[str, _Tab] = {}
        self._made: dict[str, _Tab] = {}  # a closed tab's fields, for when it is opened again
        self._facts: dict[str, dict[str, list[Fact]]] = {}  # tab key -> its errors
        window.core.facts.replace_source(SOURCE, {})  # those of the last session

    def open(self, run: Run) -> None:
        key = f"{_PREFIX}{run.id}:{run.workflow}"
        tab = self._tabs[key] = self._made[key] = self._made.get(key) or self._make_tab(key, run)
        tab.run = run
        self.w._open_tool_tab(key)
        self._read_run(key)

    def build_tab(self, vb, key: str) -> None:
        tab = self._tabs[key]
        vb.vstack(
            lambda: (
                vb.hstack(
                    lambda: (
                        *((vb.widget(tab.fix),) if self._give is not None else ()),
                        vb.widget(tab.rerun), vb.widget(tab.browser), vb.widget(tab.refresh), vb.spacer(),
                    )
                ),
                vb.log_view(tab.document),
            )
        )

    def tabs_closed(self, names: set[str]) -> set[str]:
        for key in [key for key in self._tabs if key not in names]:
            del self._tabs[key]
            if self._facts.pop(key, None):
                self._publish()
        return {name for name in names if not is_run_key(name)}

    def _make_tab(self, key: str, run: Run) -> _Tab:
        root = self.w.core.workspace.root
        document = self.w.new_document("")
        document.set_link_click(lambda target: self.w._open_link(target, document.text))
        make = lambda what, text: late_field(self.w, prism.button(text, primary=False), f"ci_{run.id}_{what}")
        tab = _Tab(
            run,
            document,
            # A compiler names files from its build folder, whichever it was: "../src/a.cpp".
            ConsoleLog(document, lambda: [root, root / "build"], root),
            make("fix", "Give to an agent…"),
            make("rerun", "Rerun failed jobs"),
            make("browser", "Open in browser"),
            make("refresh", "Refresh"),
        )
        tab.fix.observe(lambda _clicks: self._fix(key))
        tab.rerun.observe(lambda _clicks: self._rerun(key))
        tab.browser.observe(lambda _clicks: self._open_web(tab.run.url))
        tab.refresh.observe(lambda _clicks: self._read_run(key))
        return tab

    def _read_run(self, key: str) -> None:
        self.w.status.value = "Reading the run…"
        self._submit(self._read, self._tabs[key].run, then=functools.partial(self._show, key))

    def _read(self, run: Run) -> _Read:
        jobs = sorted(self._github.jobs(run.id), key=lambda job: _ORDER[job.state])
        rows: list[tuple[str, str]] = []
        errors: dict[str, list[Fact]] = {}
        sources = CompiledSources(self._github.root)
        for job in (job for job in jobs if job.state == "failing"):
            rows += [(f"── {job.name} ──", "warning")]
            try:
                lines = failure_lines(self._github.failure_log(job.id))
            except RuntimeError as error:  # GitHub drops logs after some months
                rows += [(f"No log: {error}", "muted"), ("", "normal")]
                continue
            rows += [(line, "error" if line.startswith("##[error]") else "normal") for line in lines[-_SHOWN_LINES:]]
            rows.append(("", "normal"))
            for path, found in diagnostics(job.name, lines, self._is_file, sources).items():
                errors.setdefault(path, []).extend(found)
        same = self._same_here(run.commit)
        rows += [*_summary(run, jobs), *_error_rows(errors, same)]
        return _Read(rows, {path: facts for path, facts in errors.items() if same(path)})

    def _is_file(self, path: str) -> bool:
        return (self._github.root / path).is_file()

    def _same_here(self, commit: str) -> Callable[[str], bool]:
        """Whether a file here is as it was at `commit`: else the lines of its errors have moved."""
        git = Git(self._github.root)

        @functools.cache
        def same(path: str) -> bool:
            return git._run(["git", "diff", "--quiet", commit, "--", path])[0] == 0

        return same

    def _show(self, key: str, future) -> None:
        tab = self._tabs.get(key)
        if tab is None:
            return  # closed meanwhile
        try:
            read = future.result()
        except (RuntimeError, OSError) as error:
            self.w.status.value = f"gh: {error}"
            return
        tab.log.clear()
        tab.log.reset_colour()
        tab.log.write_rows(read.rows)
        count = sum(map(len, read.facts.values()))
        self.w.status.value = f"{count} CI error{'s' if count != 1 else ''} in Problems, file by file" if count else ""
        self._facts[key] = read.facts
        self._publish()

    def _publish(self) -> None:
        merged: dict[str, list[Fact]] = {}
        for by_path in self._facts.values():
            for path, facts in by_path.items():
                merged.setdefault(path, []).extend(facts)
        self.w.core.facts.replace_source(SOURCE, merged)

    def _fix(self, key: str) -> None:
        run = self._tabs[key].run
        if key not in self._facts:
            self.w.status.value = "Wait for the log first"
        elif run.state != "failing":
            self.w.status.value = "This run did not fail"
        else:
            self._give(run_task(run, self._tabs[key].document.text))

    def _rerun(self, key: str) -> None:
        self.w.status.value = "Asking GitHub to run them again…"
        self._submit(self._github.rerun_failed, self._tabs[key].run.id, then=functools.partial(self._rerun_done, key))

    def _rerun_done(self, key: str, future) -> None:
        try:
            ok, said = future.result()
        except OSError as error:
            ok, said = False, str(error)
        if ok and key in self._tabs:
            self._read_run(key)
        self.w.status.value = "The failed jobs run again" if ok else f"gh: {' '.join(said.split())}"


def _job_row(job: Job) -> tuple[str, str]:
    steps = f": {', '.join(job.failed_steps)}" if job.failed_steps else ""
    return f"{MARKS.get(job.state, '–')} {job.name}{steps}", _TONES[job.state]


def _summary(run: Run, jobs: list[Job]) -> list[tuple[str, str]]:
    """At the end, where a log opens."""
    passing = sum(job.state == "passing" for job in jobs)
    return [
        (f"{run.workflow}, {run.branch}, {run.commit[:9]}: {run.title}", "normal"),
        *(_job_row(job) for job in jobs if job.state != "passing"),
        *([(f"{MARKS['passing']} {passing} passing", "muted")] if passing else []),
    ]


def _error_rows(errors: dict[str, list[Fact]], same: Callable[[str], bool]) -> list[tuple[str, str]]:
    return [
        (f"{path}:{fact.location.range.start.line + 1}: {fact.message}{'' if same(path) else ' (changed since)'}", "error")
        for path, facts in errors.items()
        for fact in facts
    ]
