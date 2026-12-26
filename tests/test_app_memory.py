"""The Variables panel: what the kernel of a script or of a notebook has in memory, and one of them as a table."""

import json

import pytest

from candide.core.trust import Trust
from tests.test_app_scripts import Shown, fake_kernel  # noqa: F401

SCRIPT = """\
# %% One
speeds = [3, 5, 8]
name = "wind"
_kept = 1

# %% Two
speeds.append(9)

# %% Slow
import time
while not done: time.sleep(0.01)
"""


class Memory(Shown):
    def names(self):
        return [each.name for each in self.window.me_source.variables]

    def row(self, name):
        return next(tuple(each) for each in self.window.me_source.variables if each.name == name)

    def open(self, name):
        self.window._post(lambda: self.window._memory._open(self.names().index(name)))


def test_what_a_script_has_in_memory_is_listed_after_each_cell(tmp_path):
    with Memory(tmp_path, SCRIPT) as shown:
        assert "variables" in shown.window.core.panels.held_back
        shown.choose("Run Cell", line=0)
        shown.until(lambda: shown.names() == ["speeds", "name"])
        assert "variables" not in shown.window.core.panels.held_back
        assert shown.row("speeds") == ("speeds", "list", "3", "[3, 5, 8]", True)
        assert shown.window.me_said.value == "In the memory of a.py"
        shown.choose("Run Cell", line=6)
        shown.until(lambda: shown.row("speeds")[3] == "[3, 5, 8, 9]")
        shown.window._post(lambda: shown.window._scripts.act("Restart Kernel"))
        shown.until(lambda: shown.names() == [])


def test_one_opens_as_a_table_that_follows_the_cells(tmp_path):
    with Memory(tmp_path, SCRIPT) as shown:
        shown.choose("Run Cell", line=0)
        shown.until(lambda: "speeds" in shown.names())
        shown.open("name")
        shown.until(lambda: shown.window.status.value == "name = 'wind'")
        shown.open("speeds")
        key = "variable:a.py:speeds"
        shown.until(lambda: shown.window.current_file.value == key)
        page = shown.window._file_pages._pages[key]
        shown.until(lambda: "3 rows" in page.note.value)
        assert shown.names() == ["speeds", "name"]  # those of the script, still
        shown.window._post(lambda: shown.window._scripts.run_cells("a.py", [1]))
        shown.until(lambda: "4 rows" in page.note.value)


def test_a_table_of_a_kernel_that_ended_says_so(tmp_path):
    with Memory(tmp_path, SCRIPT) as shown:
        shown.choose("Run Cell", line=0)
        shown.until(lambda: "speeds" in shown.names())
        shown.window._post(lambda: shown.window._scripts._scripts["a.py"].session.stop())
        shown.window._post(lambda: shown.window._file_pages.open_variable("a.py", "speeds"))
        key = "variable:a.py:speeds"
        shown.until(lambda: key in shown.window._file_pages._pages and "has ended" in shown.window._file_pages._pages[key].note.value)


def test_nothing_is_asked_of_a_kernel_that_works(tmp_path):
    with Memory(tmp_path, "done = False\n" + SCRIPT) as shown:
        shown.choose("Run All Cells")
        shown.until(lambda: shown.script.session.ran == 3)
        session = shown.script.session
        assert session.busy and shown.names() == []
        shown.window._post(lambda: shown.window._scripts.act("Interrupt"))
        shown.until(lambda: shown.names() == ["done", "speeds", "name"])


def test_those_of_a_notebook(tmp_path):
    cell = {"cell_type": "code", "id": "one", "execution_count": None, "metadata": {}, "outputs": [], "source": ["x = {'a': 1}"]}
    (tmp_path / "b.ipynb").write_text(json.dumps({"cells": [cell], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}))
    Trust().trust(tmp_path)
    with Memory(tmp_path, SCRIPT) as shown:
        shown.choose("Run Cell", line=0)
        shown.until(lambda: shown.names() == ["speeds", "name"])
        shown.window._post(lambda: shown.window._open("b.ipynb"))
        shown.until(lambda: shown.window.current_file.value == "b.ipynb" and shown.window._notebooks.shown() is not None and shown.window._notebooks.shown().book is not None)
        shown.window._post(lambda: shown.window._cells_chosen("Run All Cells"))
        shown.until(lambda: shown.names() == ["x"])
        shown.window._post(lambda: shown.window._open("a.py"))
        shown.until(lambda: shown.names() == ["speeds", "name"])


def test_an_agent_reads_them(tmp_path):
    with Memory(tmp_path, SCRIPT) as shown:
        run = shown.window.core.commands.run
        with pytest.raises(ValueError, match="no kernel runs"):
            run("notebook.variables", path="a.py")
        shown.choose("Run Cell", line=0)
        shown.until(lambda: shown.names() == ["speeds", "name"])
        assert run("notebook.variables", path="a.py") == [
            {"name": "speeds", "type": "list", "size": "3", "value": "[3, 5, 8]"}, {"name": "name", "type": "str", "size": "4", "value": "'wind'"},
        ]
