"""A Python script whose `# %%` pieces run in a kernel, in a headless window; the kernel needs no Jupyter."""

import os
import pathlib
import sys

import prism
import pytest

from candide.app import build_window
from candide.core import notebook as nb
from candide.core.core import open_workspace
from candide.core.notebook_kernel import HELPER
from candide.core.trust import Trust
from candide.ui import notebook_kernels, script_results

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

    def __init__(self, tmp_path, text=SCRIPT, trusted=True, seconds=20):
        self._seconds = seconds
        self.file = tmp_path / "a.py"
        self.file.write_text(text)
        if trusted:
            Trust().trust(tmp_path)
        self.window = build_window(open_workspace(tmp_path), self.file)

    def __enter__(self):
        self._running = prism.headless(self.window, timeout=self._seconds)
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


def test_a_package_a_cell_lacks_is_offered_and_the_cell_runs_again(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "1"\n')
    asked = []
    with Shown(tmp_path, "# %%\nimport sys\nsys.path.insert(0, '')\nimport late_one\nprint(late_one.x)\n") as shown:
        monkeypatch.setattr(shown.window._python, "lacks", lambda *told: asked.append(told))
        shown.choose("Run Cell", line=0)
        shown.until(lambda: len(asked) == 1)
        who, modules, again, afresh, imports = asked[0]
        assert (who, modules, imports()) == ("This needs", ("late_one",), ("late_one",))
        (tmp_path / "late_one.py").write_text("x = 7\n")
        turn = shown.script.session.turn
        shown.window._post(again)
        shown.until(lambda: shown.results()[0][2] == "7")
        assert shown.script.session.turn == turn
        shown.window._post(afresh)
        shown.until(lambda: shown.script.session.turn > turn and not shown.script.session.busy and shown.results()[0][2] == "7")
        assert len(asked) == 1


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


def test_a_script_is_saved_as_a_notebook_with_its_results_and_back(tmp_path):
    (tmp_path / "a.ipynb").write_text("the user's own")
    with Shown(tmp_path) as shown:
        shown.choose("Run All Cells")
        shown.until(lambda: len(shown.results()) == 3 and not shown.script.session.busy)
        shown.window._post(lambda: (shown.document.replace((7, 0), (7, 0), "10 * "), shown.window._cells_chosen("Save as a Notebook")))
        shown.until(lambda: shown.window._path is None and (tmp_path / "a_2.ipynb").exists() and shown.window.current_file.value == "a_2.ipynb")

        assert (tmp_path / "a.ipynb").read_text() == "the user's own"
        book = nb.read((tmp_path / "a_2.ipynb").read_bytes())
        assert [nb.source_of(cell) for cell in book.cells][:3] == ["speed = 3", "## Twice", 'speed *= 2\nprint("twice", speed)']
        assert [len(nb.outputs_of(cell)) for cell in book.cells if cell["cell_type"] == "code"] == [0, 1, 0]
        shown.until(lambda: "1 changed since" in shown.window.status.value)

        shown.until(lambda: shown.window._notebooks.frozen("a_2.ipynb") is not None)
        shown.window._post(lambda: shown.window._cells_chosen("Save as a Python Script"))
        shown.until(lambda: (tmp_path / "a_2.py").exists() and shown.window._path == "a_2.py")
        assert "# %% [markdown]\n# ## Twice\n\n# %%\nspeed *= 2" in (tmp_path / "a_2.py").read_text()


def _close_tab(shown, path="a.py"):
    shown.window._post(lambda: shown.window.open_files.replace_all([each for each in shown.window.open_files.to_list() if each != path]))
    shown.until(lambda: path not in shown.window.open_files.to_list())


def test_a_script_opened_again_has_its_cells(tmp_path):
    with Shown(tmp_path) as shown:
        shown.until(lambda: shown.window._scripts.has_pieces)
        _close_tab(shown)
        shown.until(lambda: "a.py" not in shown.window._scripts._scripts)
        shown.window._post(lambda: shown.window._open("a.py"))
        shown.until(lambda: shown.window._scripts.has_pieces and shown.window.cells_menu_there.value)


def test_an_agent_runs_a_script_where_the_user_sees_it(tmp_path):
    with Shown(tmp_path) as shown:
        shown.choose("Run Cell", line=0)
        shown.until(lambda: shown.results())
        _close_tab(shown)
        _ran(shown, "notebook.run_script", path="a.py", cells=["1"])
        assert "a.py" in shown.window.open_files.to_list()


def test_the_words_above_the_cells_follow_a_new_name(tmp_path):
    with Shown(tmp_path) as shown:
        shown.until(lambda: shown.window._scripts.has_pieces)
        clicks = []
        side = shown.window._scripts
        written, side._write_words = side._write_words, lambda path, now: (clicks.append(path), written(path, now))
        shown.window._post(lambda: shown.window._moves.rename("a.py", "b.py"))
        shown.until(lambda: "b.py" in side._scripts and "b.py" in clicks)


def test_the_script_knows_where_it_is_in_each_kernel(tmp_path):
    with Shown(tmp_path, "# %%\nprint(__file__.endswith('a.py'))\n") as shown:
        for turn in range(2):
            shown.choose("Run Cell", line=1)
            shown.until(lambda: shown.results() and shown.results()[0][2] == "True" and not shown.script.session.busy)
            shown.choose("Clear All Results")
            shown.choose("Restart Kernel")
            shown.until(lambda: not shown.results() and shown.script.session.ready)


def test_a_missing_package_is_offered_once_with_what_was_asked(tmp_path, monkeypatch):
    offered = []
    with Shown(tmp_path, SCRIPT) as shown:
        monkeypatch.setattr(shown.window._python, "offer_package", lambda package, then: offered.append((package, then)))
        monkeypatch.setattr(notebook_kernels, "kernel_command", lambda root: [sys.executable, "-c", "print('{\"say\": \"missing\", \"package\": \"ipykernel\"}')"])
        shown.choose("Run Cell", line=0)
        shown.until(lambda: "has no ipykernel" in shown.script.state.value and not shown.script.session.alive)
        shown.window._post(lambda: shown.window._scripts._changed(shown.script))
        looked = []
        shown.window._post(lambda: looked.append(1))
        shown.until(lambda: looked)
        assert [package for package, _ in offered] == ["ipykernel"]
        monkeypatch.setattr(notebook_kernels, "kernel_command", lambda root: [sys.executable, str(FAKE)])
        shown.window._post(offered[0][1])
        shown.until(lambda: shown.results() and shown.results()[0][0] == "[1]")


REAL = os.environ.get("CANDIDE_KERNEL_PYTHON")
WITH_A_FUNCTION = """\
def half(x):
    y = x / 2
    return y

# %% Use
a = half(8)
b = a + 1
print(b)

# %% Wrong
half("x")
"""


@pytest.mark.skipif(REAL is None, reason="needs a Python with ipykernel: CANDIDE_KERNEL_PYTHON")
def test_a_cell_is_debugged_in_its_real_kernel(tmp_path, monkeypatch):
    pytest.importorskip("debugpy")
    monkeypatch.setattr(notebook_kernels, "kernel_command", lambda root: [REAL, "-I", str(HELPER)])
    with Shown(tmp_path, WITH_A_FUNCTION, seconds=170) as shown:
        debugger = shown.window.core.debugger
        paused = lambda line: debugger.state.status == "paused" and debugger.state.frames[0].line == line
        wait = lambda reached: shown.app.wait_until(reached, 60)

        shown.choose("Run Cell", line=0)
        wait(lambda: shown.script.runs and not shown.script.session.busy)
        shown.choose("Debug Cell", line=6)  # no breakpoint there: at its first line
        wait(lambda: paused(5))
        shown.window.core.commands.run("debug.step_over")
        wait(lambda: paused(6))
        shown.window.core.commands.run("debug.restart")
        wait(lambda: paused(5))
        shown.window.core.commands.run("debug.step_over")
        wait(lambda: paused(6))
        assert debugger.state.frames[0].path == "a.py" and len(debugger.state.frames) == 1
        shown.window.core.commands.run("debug.continue")
        wait(lambda: shown.results()[-1][2] == "5.0" and debugger.state.status == "ended" and not shown.script.session.busy)

        shown.window.core.breakpoints.toggle("a.py", 1)  # in what another cell made, and a second time in this kernel
        shown.window.core.breakpoints.toggle("a.py", 7)
        shown.choose("Debug Cell", line=6)
        wait(lambda: paused(1))
        assert [frame.name for frame in debugger.state.frames][:1] == ["half"]
        shown.window.core.commands.run("debug.stop")
        wait(lambda: debugger.state.status == "ended" and not shown.script.session.busy)
        assert "KeyboardInterrupt" in shown.results()[-1][2]

        shown.choose("Run Cell", line=10)  # its error names the script
        wait(lambda: not shown.script.session.busy and "a.py:2" in shown.results()[-1][2] and "a.py:11" in shown.results()[-1][2])


@pytest.mark.skipif(REAL is None, reason="needs a Python with ipykernel: CANDIDE_KERNEL_PYTHON")
def test_a_cell_is_profiled_in_its_real_kernel(tmp_path, monkeypatch):
    monkeypatch.setattr(notebook_kernels, "kernel_command", lambda root: [REAL, "-I", str(HELPER)])
    text = "import time\n\ndef slow():\n    end = time.monotonic() + 1\n    while time.monotonic() < end:\n        pass\n\n# %% Slow\nslow()\n\n# %% Magic\n%%capture\n1 / 0\n"
    with Shown(tmp_path, text, seconds=170) as shown:
        shown.choose("Run Cell", line=0)
        shown.app.wait_until(lambda: shown.script.runs and not shown.script.session.busy, 60)
        shown.choose("Profile Cell", line=8)
        shown.app.wait_until(lambda: shown.window.status.value.startswith("Profiled: "), 60)
        assert shown.window.pf_title.value.startswith("Slow, a.py: ")
        shown.window._post(lambda: shown.window._profile.open_label("slow"))
        shown.until(lambda: shown.window._path == "a.py" and shown.document.caret[0] == 2)

        shown.choose("Run Cell", line=12)  # its first line is its own: the others are numbered from there
        shown.app.wait_until(lambda: not shown.script.session.busy and "ZeroDivisionError" in shown.results()[-1][2], 60)
        assert "Cell In[" in shown.results()[-1][2] and "a.py" not in shown.results()[-1][2]


@pytest.mark.skipif(REAL is None, reason="needs a Python with ipykernel: CANDIDE_KERNEL_PYTHON")
def test_a_kernel_without_a_debugger_says_so(tmp_path, monkeypatch):
    pytest.importorskip("debugpy")
    monkeypatch.setattr(notebook_kernels, "kernel_command", lambda root: [REAL, "-I", str(HELPER)])
    with Shown(tmp_path, "# %%\nimport sys\nsys.modules['debugpy'] = None\n\n# %%\nprint(1)\n", seconds=170) as shown:
        shown.choose("Run Cell", line=1)
        shown.app.wait_until(lambda: shown.script.runs and not shown.script.session.busy, 60)
        shown.choose("Debug Cell", line=5)
        shown.app.wait_until(lambda: "Not debugged" in shown.window.status.value and "debugpy" in shown.window.status.value, 60)
        shown.app.wait_until(lambda: shown.window.core.debugger.state.status == "ended", 30)


def test_the_texts_of_a_script_read_among_its_results(tmp_path):
    with Shown(tmp_path, "x = 1\n\n# %% [markdown] Twice\n# So **bold**\n\n# %% Show\nx\n") as shown:
        shown.until(lambda: shown.window._scripts.has_pieces)
        assert shown.results() == []
        shown.choose("Run All Cells")
        shown.until(lambda: [text.split("\n") for _count, _name, text in shown.results()] == [[""], ["Twice", "So bold"], ["1"]])
        views = [run.view.has_head.value for run in shown.script.in_order()]
        assert views == [True, False, True]

        shown.window._post(lambda: shown.document.replace((3, 0), (3, 5), "# Now "))
        shown.until(lambda: "Now bold" in shown.results()[1][2])
        shown.choose("Clear All Results")
        shown.until(lambda: shown.results() == [])


def test_the_results_are_back_when_the_script_is_opened_again(tmp_path):
    with Shown(tmp_path) as shown:
        shown.choose("Run All Cells")
        shown.until(lambda: [text for _count, _name, text in shown.results()] == ["", "twice 6", "6"])
    with Shown(tmp_path, SCRIPT.replace("# %% Twice", "# %% More\n\n# %% Twice").replace("speed = 3", "speed = 4")) as shown:
        shown.until(lambda: shown.results() == [("[1]", "speed = 4", ""), ("[2]", "Twice", "twice 6"), ("[3]", "Show", "6")])
        shown.until(lambda: shown.script.in_order()[0].view.said.value == "changed since")
        assert shown.script.shown.value and not shown.script.session.alive
        shown.window._post(lambda: shown.window._scripts._hide(shown.script))
        shown.until(lambda: not shown.script.shown.value)
    with Shown(tmp_path) as shown:
        shown.until(lambda: len(shown.results()) == 3)
        assert not shown.script.shown.value
        shown.choose("Clear All Results")
        shown.until(lambda: shown.results() == [])
    with Shown(tmp_path) as shown:
        assert shown.results() == [] and not shown.script.shown.value


def test_the_results_are_back_when_its_tab_is(tmp_path):
    with Shown(tmp_path) as shown:
        shown.choose("Run Cell", line=0)
        shown.until(lambda: [count for count, _name, _text in shown.results()] == ["[1]"])
        shown.window._post(lambda: shown.script.session.stop())
        shown.until(lambda: not shown.script.session.alive)
        shown.window._post(lambda: shown.window._tabs.close_shown())
        shown.until(lambda: "a.py" not in shown.window._scripts._scripts)
        shown.window._post(lambda: shown.window._open("a.py"))
        shown.until(lambda: "a.py" in shown.window._scripts._scripts and [count for count, _name, _text in shown.results()] == ["[1]"])


def test_a_line_that_is_not_in_the_script_is_tried(tmp_path):
    with Shown(tmp_path) as shown:
        shown.choose("Run Cell", line=0)
        shown.until(lambda: len(shown.results()) == 1)
        line, side = shown.script.line, shown.window._scripts
        shown.window._post(lambda: side._try(shown.script, "speed * 2"))
        shown.until(lambda: shown.results()[-1] == ("[2]", "speed * 2", "6"))
        shown.window._post(lambda: side._try(shown.script, "speed / 0"))
        shown.until(lambda: "ZeroDivisionError" in shown.results()[-1][2])
        assert [name for _count, name, _text in shown.results()] == ["speed = 3", "speed * 2", "speed / 0"]
        assert line.text == "" and shown.document.text == SCRIPT
        shown.window._post(lambda: side._pressed_in_line(shown.script, "Up"))
        shown.until(lambda: line.text == "speed / 0")

        shown.window._post(lambda: side._go_to(shown.script, shown.script.tries[0]))
        shown.until(lambda: line.text == "speed * 2")
        shown.window._post(lambda: side._open_place("In[3]:0", "", shown.script, shown.script.tries[1]))
        shown.until(lambda: line.text == "speed / 0")
        shown.choose("Clear All Results")
        shown.until(lambda: shown.results() == [] and shown.script.tries == [])
    with Shown(tmp_path) as shown:
        assert shown.results() == []


def test_the_oldest_tries_leave(tmp_path, monkeypatch):
    monkeypatch.setattr(script_results, "_MOST_TRIES", 2)
    with Shown(tmp_path) as shown:
        for code in ("1", "2", "3"):
            shown.window._post(lambda code=code: shown.window._scripts._try(shown.script, code))
        shown.until(lambda: [text for _count, _name, text in shown.results()] == ["2", "3"])


def test_a_line_is_not_lost_when_the_folder_is_not_trusted(tmp_path):
    with Shown(tmp_path, trusted=False) as shown:
        shown.window._post(lambda: (shown.script.line.set_text("1"), shown.window._scripts._try(shown.script, "1")))
        shown.until(lambda: "trust" in shown.window.status.value)
        assert shown.script.line.text == "1" and shown.results() == []


MADE = """\
class Table: pass

table = Table()
setattr(table, "pri" + "ce", 3)

# %% Next
table
"""


def test_the_completions_have_what_the_kernel_knows(tmp_path):
    with Shown(tmp_path, text=MADE) as shown:
        shown.choose("Run Cell", line=0)
        shown.until(lambda: len(shown.results()) == 1 and not shown.script.session.busy)
        shown.window._post(lambda: (shown.document.set_caret(6, 5), shown.document.focus()))
        shown.until(lambda: shown.document.caret == (6, 5))
        shown.app.type_text(".")
        shown.until(lambda: shown.window._kernel_names._found)
        shown.app.press_keys(["Enter"])
        shown.until(lambda: shown.document.text.endswith("table.price\n"))


def test_the_line_to_try_has_completions_and_several_lines(tmp_path):
    with Shown(tmp_path, text=MADE) as shown:
        line = shown.script.line
        shown.choose("Run Cell", line=0)
        shown.until(lambda: len(shown.results()) == 1 and not shown.script.session.busy)
        shown.window._post(line.focus)
        shown.app.type_text("table")
        shown.app.type_text(".")
        shown.until(lambda: shown.window._kernel_names._found)
        shown.app.press_keys(["Enter"])
        shown.until(lambda: line.text == "table.price")
        shown.app.press_keys(["Shift+Enter"])
        shown.until(lambda: line.text == "table.price\n")
        shown.app.type_text("7")
        shown.app.press_keys(["Enter"])
        shown.until(lambda: shown.results()[-1][2] == "7" and line.text == "")
        shown.app.press_keys(["Up"])
        shown.until(lambda: line.text == "table.price\n7" and line.caret == (1, 1))


def _console(shown):
    return shown.window._scripts._scripts[script_results.CONSOLE]


def _given(shown):
    """What each line of the console gave."""
    pages = lambda run: "\n".join(text for _kind, text in (("", nb.text_of(out.get("text") or out.get("data", {}).get("text/plain", ""))) for out in nb.outputs_of(run.cell)))
    return [(run.piece.text, pages(run)) for run in _console(shown).tries]


def test_the_console_runs_lines_in_the_projects_python_with_no_script(tmp_path):
    with Shown(tmp_path) as shown:
        shown.window._post(lambda: shown.window._menu_bar._view_chosen("Console"))
        shown.until(lambda: shown.window.layout.auto_open == "console")
        shown.app.type_text("speed = 21")
        shown.app.press_keys(["Enter"])
        shown.until(lambda: _console(shown).session.ready and not _console(shown).session.busy)
        shown.app.type_text("speed * 2")
        shown.app.press_keys(["Enter"])
        shown.until(lambda: _given(shown) == [("speed = 21", ""), ("speed * 2", "42")])
        assert shown.window.layout.auto_open == "console"  # its results show in it
        assert not shown.script.session.alive and shown.document.text == SCRIPT
        assert shown.window._scripts.paths() == ["a.py"]  # no file to move, nor to keep


def test_the_variables_of_the_console_are_listed_and_it_is_named_when_one_quits(tmp_path):
    with Shown(tmp_path) as shown:
        side = shown.window._scripts
        shown.window._post(lambda: side._try(side._script(script_results.CONSOLE), "speed = 21"))
        shown.until(lambda: "variables" not in shown.window.core.panels.held_back)
        shown.until(lambda: shown.window.me_said.value == "In the memory of the console")
        shown.window._post(lambda: side._try(_console(shown), "import time; time.sleep(3)"))
        shown.until(lambda: side.running() == ["the console"])
        shown.window._post(lambda: side._actions["Interrupt"](_console(shown)))
        shown.until(lambda: side.running() == [])


def test_the_console_waits_for_a_trusted_folder(tmp_path):
    with Shown(tmp_path, trusted=False) as shown:
        side = shown.window._scripts
        shown.window._post(lambda: side._try(side._script(script_results.CONSOLE), "1"))
        shown.until(lambda: "trust" in shown.window.status.value)
        assert _given(shown) == []
