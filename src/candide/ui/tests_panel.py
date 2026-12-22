"""The Tests panel: the project's pytest tests with their last results, run from here or from the
Run menu. The runs go through the window's build worker, one at a time; results are posted back."""

from __future__ import annotations

from candide.plugins.pytest_model import Test, at_line
from candide.ui.tests_view import summary

PANEL = "tests"
MENU = ["Run", "Debug", "Open", "-", "Copy name", "Copy error"]
NO_TESTS = "This project has no pytest test file"


class TestsSide:
    """Held by the window, `w`: its tests_* fields."""

    __test__ = False

    def __init__(self, window, copy):
        self.w = window
        self._copy = copy
        self._running = 0
        self._unfolded: set[int] = set()  # groups opened for a failure: the user may fold them again
        source = window.tests_source
        source.run, source.open = lambda key: self.run([key]), self._open
        window.tests_rows.observe_activate(source.activate)
        window.tests_menu.on_open(lambda: MENU if window.tests_rows.selected is not None else [])
        window.tests_menu.on_choice(self._chosen)
        window.tests_failed_only.observe(lambda _on: self.refresh())
        for button, act in (
            (window.tests_run, lambda: self.run()),
            (window.tests_run_failed, self.run_failed),
            (window.tests_find, lambda: self._start("tests.find")),
            (window.tests_stop, self.stop),
        ):
            button.observe(lambda _clicks, act=act: act())
        window.core.panels.add(PANEL, "Tests", self.build_panel, area="right")
        self._unsubscribe = window.core.tests.observe(lambda: window._post(self.refresh))
        self.refresh()

    def close(self) -> None:
        self._unsubscribe()

    def build_panel(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(
                    lambda: (
                        vb.visible_if(w.tests_idle, lambda: (
                            vb.widget(w.tests_run), vb.widget(w.tests_run_failed), vb.widget(w.tests_find),
                        )),
                        vb.visible_if(w.tests_busy, lambda: vb.widget(w.tests_stop)),
                    )
                ),
                vb.hstack(lambda: (vb.widget(w.tests_failed_only), vb.widget(w.tests_coverage))),
                vb.widget(w.tests_summary),
                vb.tree(w.tests_rows, detail=False, filter=True),
                vb.context_menu(w.tests_menu),
            )
        )

    def refresh(self) -> None:
        w, tests = self.w, self.w.core.tests.known()
        w.tests_source.show(tests, w.tests_failed_only.value)
        w.tests_rows.refresh()
        failed = set(w.tests_source.failed_groups())
        for node in failed - self._unfolded:
            w.tests_rows.expand(node)
        self._unfolded = failed
        w.tests_summary.value = summary(tests.values(), self._running > 0)

    def run(self, ids: list[str] | None = None) -> None:
        self._start("tests.run", ids=ids, coverage=self.w.tests_coverage.value)

    def run_failed(self) -> None:
        self._start("tests.run_failed")

    def run_at_caret(self) -> None:
        if (id := self._at_caret()) is not None:
            self.run([id])

    def debug_at_caret(self) -> None:
        if (id := self._at_caret()) is not None:
            self._debug(id)

    def stop(self) -> None:
        self.w._run_command("tests.stop")  # on the command worker: the build worker is running them

    def _debug(self, id: str) -> None:
        self.w._start_debugging(self.w.core.languages.get("python"), "debug.test", {"id": id})

    def _start(self, command: str, **arguments) -> None:
        self._running += 1
        self._show_running()
        future = self.w._run_command(command, worker=self.w._builder, **arguments)
        future.add_done_callback(lambda _future: self.w._post(self._ended))

    def _ended(self) -> None:
        self._running -= 1
        self._show_running()

    def _show_running(self) -> None:
        self.w.tests_busy.value = self._running > 0
        self.w.tests_idle.value = self._running == 0
        self.refresh()

    def _at_caret(self) -> str | None:
        here = self.w._caret_line()
        id = None if here is None else at_line(self.w.core.tests.known().values(), *here)
        if id is None:
            self.w.status.value = "No known test at the caret: \u201cFind\u201d in the Tests panel looks for new ones"
        return id

    def _chosen(self, label: str) -> None:
        source, node = self.w.tests_source, self.w.tests_rows.selected
        if node is None:
            return
        if label == "Run":
            self.run([source.key_of(node)])
        elif label == "Debug":
            self._debug(source.key_of(node))
        elif label == "Open" and (test := source.test_of(node)) is not None:
            self.w._go_to_line(test.path, 0 if source.is_file(node) else test.line)
        elif label == "Copy name":
            self._copy(source.key_of(node))
        elif label == "Copy error":
            self._copy(source.message_of(node))

    def _open(self, test: Test) -> None:
        """Where it failed, else where it is written."""
        self.w._go_to_line(*(test.failed_at or (test.path, test.line)))
