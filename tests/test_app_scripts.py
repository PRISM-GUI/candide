"""A Python script whose `# %%` pieces run in a kernel, in a headless window; the kernel needs no Jupyter."""

import pathlib
import sys

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.ui import notebook_kernels

pytestmark = pytest.mark.skipif(not prism.has_markdown, reason="built without Markdown")
FAKE = pathlib.Path(__file__).parent / "core" / "fake_kernel.py"
SCRIPT = """\
speed = 3

# %% Twice
speed *= 2
print("twice", speed)

# %% Show
speed
"""


@pytest.fixture(autouse=True)
def fake_kernel(monkeypatch):
    monkeypatch.setattr(notebook_kernels, "kernel_command", lambda root: [sys.executable, str(FAKE)])


class Shown:
    """The window and its script."""

    def __init__(self, tmp_path, text=SCRIPT, trusted=True):
        self.file = tmp_path / "a.py"
        self.file.write_text(text)
        if trusted:
            Trust().trust(tmp_path)
        self.window = build_window(open_workspace(tmp_path), self.file)

    def __enter__(self):
        self._running = prism.headless(self.window, timeout=20)
        self.app = self._running.__enter__()
        self.until(lambda: self.window._path == "a.py")
        return self

    def __exit__(self, *error):
        try:
            self._running.__exit__(*error)
        finally:
            self.window.close()

    @property
    def document(self):
        return self.window._documents["a.py"]

    @property
    def script(self):
        return self.window._scripts._scripts["a.py"]

    def until(self, reached):
        self.app.wait_until(reached, 10)

    def choose(self, label, line=None):
        def act():
            if line is not None:
                self.document.set_caret(line, 0)
            (self.window._run_chosen if label == "Run Selected Lines" else self.window._cells_chosen)(label)

        self.window._post(act)

    def results(self):
        """Of each piece that ran: what is beside it, its name, what it gave."""
        return [
            (run.view.count.value, run.view.title.text, "\n".join(doc.text for doc in run.view.results.docs()))
            for run in self.script.in_order()
        ]


def test_the_cell_of_the_caret_runs_and_its_result_is_beside_the_script(tmp_path):
    with Shown(tmp_path) as shown:
        assert not shown.script.shown.value
        shown.choose("Run Cell", line=0)
        shown.choose("Run Cell", line=4)

        shown.until(lambda: shown.results() == [("[1]", "speed = 3", ""), ("[2]", "Twice", "twice 6")])
        assert shown.script.shown.value


def test_running_again_replaces_the_result(tmp_path):
    with Shown(tmp_path) as shown:
        shown.choose("Run All Cells")
        shown.until(lambda: [text for _count, _name, text in shown.results()] == ["", "twice 6", "6"])
        shown.choose("Run Cell", line=3)
        shown.until(lambda: [text for _count, _name, text in shown.results()] == ["", "twice 12", "6"])


def test_the_words_above_a_cell_run_it(tmp_path):
    with Shown(tmp_path) as shown:
        side = shown.window._scripts
        shown.window._post(lambda: side._word_clicked("a.py", 2, "Run Above"))
        shown.until(lambda: [name for _count, name, _text in shown.results()] == ["speed = 3", "Twice"])
        shown.window._post(lambda: side._word_clicked("a.py", 2, "Run Cell"))
        shown.until(lambda: shown.results()[-1] == ("[3]", "Show", "6"))


def test_run_and_go_down(tmp_path):
    with Shown(tmp_path) as shown:
        shown.choose("Run Cell and Go Down", line=0)
        shown.until(lambda: shown.document.caret[0] == 3)


def test_a_result_follows_its_cell_when_the_script_changes(tmp_path):
    with Shown(tmp_path) as shown:
        shown.choose("Run Cell", line=0)
        shown.choose("Run Cell", line=3)
        shown.until(lambda: len(shown.results()) == 2 and shown.results()[1][2] == "twice 6")

        shown.document.set_text(SCRIPT.replace("# %% Twice", "# %% New\npass\n\n# %% Twice").replace("*= 2", "*= 3"))

        shown.until(lambda: [run.view.said.value for run in shown.script.in_order()] == ["", "changed since"])
        assert shown.results()[1][2] == "twice 6"
        shown.document.set_text("speed = 3\n")
        shown.until(lambda: shown.results() == [])


def test_selected_lines_run_in_the_same_kernel(tmp_path):
    with Shown(tmp_path, "if True:\n    x = 4\n    x * 2\n") as shown:
        assert not shown.window.cells_menu_there.value
        shown.document.set_caret(1, 0)
        shown.document.set_caret(2, 9, extend=True)
        shown.choose("Run Selected Lines")
        shown.until(lambda: shown.results() == [("[1]", "Lines 2 to 3", "8")])
        shown.document.set_caret(1, 0)
        shown.choose("Run Selected Lines")
        shown.until(lambda: shown.results() == [("[2]", "Line 2", "")])


def test_an_error_leads_to_the_line_of_the_script(tmp_path):
    with Shown(tmp_path, SCRIPT + "\n# %% Wrong\nprint('Cell In[1], line 12')\n") as shown:
        shown.choose("Run Cell", line=11)
        shown.until(lambda: shown.results() == [("[1]", "Wrong", "Cell In[1], line 12")])
        run = shown.script.in_order()[0]
        shown.window._post(lambda: shown.window._scripts._open_place("In[1]:11", "", shown.script, run))
        shown.until(lambda: shown.document.caret == (11, 0))


def test_a_script_knows_where_it_is(tmp_path):
    with Shown(tmp_path, "# %%\n__file__\n") as shown:
        shown.choose("Run Cell", line=1)
        shown.until(lambda: shown.results() == [("[2]", "__file__", repr(str(tmp_path / "a.py")))])


def test_a_script_that_nobody_trusts_does_not_run(tmp_path):
    with Shown(tmp_path, trusted=False) as shown:
        shown.choose("Run Cell", line=0)
        shown.until(lambda: "trust this folder first" in shown.window.status.value)
        assert shown.results() == [] and not shown.script.session.alive


def test_the_results_are_hidden_and_cleared(tmp_path):
    with Shown(tmp_path) as shown:
        shown.choose("Run Cell", line=0)
        shown.until(lambda: len(shown.results()) == 1 and not shown.script.session.busy)
        shown.script.tools["Hide"].value += 1
        shown.until(lambda: not shown.script.shown.value)
        shown.choose("Clear All Results")
        shown.until(lambda: shown.results() == [] and shown.script.names.to_list() == [])


def test_the_menu_of_cells_is_there_for_a_script_that_has_some(tmp_path):
    with Shown(tmp_path) as shown:
        shown.until(lambda: shown.window.cells_menu_there.value)
        assert "Run Cell" in shown.window._editor_menu_items()
        shown.document.set_text("x = 1\n")
        shown.until(lambda: not shown.window.cells_menu_there.value)


def test_what_the_code_asks_is_answered_beside_it(tmp_path):
    with Shown(tmp_path, "# %%\nprint('hello', input('Who?'))\n") as shown:
        shown.choose("Run Cell", line=1)
        view = lambda: shown.script.in_order()[0].view.results
        shown.until(lambda: shown.script.runs and view().shown_names == ["ask"])
        shown.window._post(lambda: shown.window._scripts._answer(shown.script, shown.script.in_order()[0], "Ana"))
        shown.until(lambda: shown.results()[0][2] == "Who?Ana\nhello Ana")


def test_a_script_that_moves_keeps_its_results(tmp_path):
    with Shown(tmp_path) as shown:
        shown.choose("Run Cell", line=0)
        shown.until(lambda: len(shown.results()) == 1 and not shown.script.session.busy)
        script = shown.script
        shown.window._post(lambda: shown.window._scripts.moved("a.py", "b.py"))
        shown.until(lambda: shown.window._scripts._scripts.get("b.py") is script and script.path == "b.py")


def _ran(shown, name, **args):
    """The command's answer, run on another thread as the MCP server runs it."""
    future = shown.window._runner.submit(shown.window.core.commands.run, name, **args)
    shown.until(future.done)
    return future.result()


def test_an_agent_runs_parts_of_a_script(tmp_path):
    with Shown(tmp_path) as shown:
        answer = _ran(shown, "notebook.run_script", path="a.py", cells=["1", "Twice"])

        assert answer == {"kernel": "idle", "ran": [{"name": "speed = 3", "run": 1, "results": []}, {"name": "Twice", "run": 2, "results": ["twice 6"]}]}
        assert shown.script.shown.value
        with pytest.raises(ValueError, match="Twice, Show"):
            _ran(shown, "notebook.run_script", path="a.py", cells=["Thrice"])
        with pytest.raises(ValueError, match="no Python script"):
            _ran(shown, "notebook.run_script", path="../a.py")


def test_an_agent_runs_what_it_just_wrote(tmp_path):
    with Shown(tmp_path) as shown:
        shown.file.write_text("# %% New\nprint('new')\n")
        answer = _ran(shown, "notebook.run_script", path="a.py")
        assert [run["name"] for run in answer["ran"]] == ["New"]
