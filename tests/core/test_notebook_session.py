import base64
import json
import os
import pathlib
import queue
import subprocess
import sys
import time
import types

import pytest

from candide.core import notebook as nb
from candide.core import profiles
from candide.core.profile_processes import with_processes
from candide.core.notebook_kernel import HELPER, Kernel, understood
from candide.core.notebook_session import Session

FAKE = pathlib.Path(__file__).with_name("fake_kernel.py")


class Window:
    """The window's thread: runs here what is posted."""

    def __init__(self, tmp_path, command=(sys.executable, str(FAKE)), env=None):
        self.posted: queue.Queue = queue.Queue()
        self.kernels: list[Kernel] = []
        self.session = Session(lambda hear: self._start(command, tmp_path, hear, env), self.posted.put, lambda: None)

    def _start(self, command, folder, hear, env):
        self.kernels.append(Kernel(list(command), folder, hear, env))
        return self.kernels[-1]

    def until(self, reached, seconds=60):
        end = time.monotonic() + seconds
        while not reached():
            self.posted.get(timeout=max(0.01, end - time.monotonic()))()

    def run(self, *cells):
        self.session.run(list(cells))
        self.until(lambda: not self.session.busy)


@pytest.fixture
def window(tmp_path):
    window = Window(tmp_path)
    yield window
    window.session.stop()
    for kernel in window.kernels:
        kernel._process.wait(10)


def _cells(*sources):
    book = nb.empty()
    return [nb.new_cell(book, "code", source) for source in sources]


def _text(cell):
    return "".join(nb.text_of(output.get("text", "")) for output in cell["outputs"])


def test_cells_run_one_after_the_other_and_share_their_names(window):
    first, second = _cells("x = 20\nprint('hello')", "x + 1")
    window.run(first, second)
    assert _text(first) == "hello\n" and first["execution_count"] == 1
    assert second["outputs"][0]["data"] == {"text/plain": ["21"]} and second["execution_count"] == 2


def test_the_kernel_works_in_the_folder_it_is_given(window, tmp_path):
    (cell,) = _cells("import os; print(os.getcwd())")
    window.run(cell)
    assert pathlib.Path(_text(cell).strip()).samefile(tmp_path)


def test_an_error_leaves_the_cells_that_waited(window):
    bad, never = _cells("1 / 0", "print(1)")
    window.run(bad, never)
    assert bad["outputs"][0]["ename"] == "ZeroDivisionError" and never["execution_count"] is None
    window.run(never)
    assert _text(never) == "1\n"


def test_the_module_a_cell_does_not_find_is_told_until_another_ran(window):
    lacking, good = _cells("import nowhere_at_all", "print(1)")
    window.run(lacking)
    assert window.session.not_found == ("nowhere_at_all",)
    window.run(good)
    assert window.session.not_found == ()


def test_a_cell_waits_once_and_markdown_never(window):
    (cell,) = _cells("1")
    window.session.run([cell, nb.new_cell(nb.empty(), "markdown", "# T")])
    window.session.run([cell])
    assert window.session.waiting == [cell]
    window.until(lambda: not window.session.busy)
    assert cell["execution_count"] == 1


def test_a_dead_kernel_is_said_and_the_next_run_starts_another(window):
    dies, after = _cells("die()", "print('again')")
    window.run(dies, after)
    assert "has ended" in window.session.trouble and not window.session.alive
    window.run(after)
    assert _text(after) == "again\n" and window.session.trouble == "" and after["execution_count"] == 1


def test_an_interrupt_ends_the_cell_and_forgets_those_that_wait(window):
    slow, never = _cells("import time\nprint('on')\nfor _ in range(600): time.sleep(.1)", "1")
    window.session.run([slow, never])
    window.until(lambda: _text(slow))
    window.session.interrupt()
    window.until(lambda: not window.session.busy)
    assert slow["outputs"][-1]["ename"] == "KeyboardInterrupt" and never["execution_count"] is None and window.session.alive


def test_a_restart_forgets_the_names_and_what_the_old_kernel_says(window):
    (slow, name) = _cells("import time\nx = 1\nprint('on')\ntime.sleep(60)", "x")
    window.session.run([slow])
    window.until(lambda: _text(slow))
    window.session.restart()
    window.kernels[0]._process.wait(10)
    window.run(name)
    assert name["outputs"][0]["ename"] == "NameError" and len(window.kernels) == 2


def test_a_line_the_code_asks_for_is_answered_and_kept_with_the_results(window):
    (cell,) = _cells("name = input('Name? ')\nprint('hello', name)\ngetpass('Key? ') == 'secret'")
    window.session.run([cell])
    window.until(lambda: window.session.question)
    assert window.session.question == ("Name? ", False) and window.session.busy
    window.session.answer("Ana")
    assert window.session.question is None
    window.until(lambda: window.session.question)
    window.session.answer("secret")
    window.until(lambda: not window.session.busy)
    assert _text(cell).startswith("Name? Ana\nhello Ana\nKey? ") and "secret" not in _text(cell)
    assert cell["outputs"][-1]["data"] == {"text/plain": ["True"]}
    window.session.answer("nobody asked")


def test_an_interrupt_ends_a_question(window):
    (cell,) = _cells("input('?')")
    window.session.run([cell])
    window.until(lambda: window.session.question)
    window.session.interrupt()
    window.until(lambda: not window.session.busy)
    assert window.session.question is None and cell["outputs"][0]["ename"] == "KeyboardInterrupt"


def _plain(cell):
    return [output["data"]["text/html"] for output in cell["outputs"]]


def test_a_display_is_drawn_again_in_each_cell_that_shows_it(window):
    first, second = _cells("show('text/html', '0', 'bar')\nshow('text/html', 'other')", "show('text/html', '1', 'bar')\nagain('text/html', '2', 'bar')")
    window.run(first)
    assert _plain(first) == [["0"], ["other"]]
    window.run(second)
    assert _plain(first) == [["2"], ["other"]] and _plain(second) == [["2"]]


def test_a_display_whose_results_were_cleared_stays_away(window):
    first, second = _cells("show('text/html', '0', 'bar')", "again('text/html', '2', 'bar')\nagain('text/html', '2', 'unknown')")
    window.run(first)
    first["outputs"] = []
    window.run(second)
    assert first["outputs"] == second["outputs"] == []


def test_what_an_ended_cells_threads_print_goes_to_that_cell(window):
    first, silent, other = _cells("print('a')", "x = 1", "late(1, 'b'); late(1, 'c\\n'); late(2, 'd'); print('other')")
    window.run(first, silent, other)
    assert [_text(cell) for cell in (first, silent, other)] == ["a\nbc\n", "d", "other\n"]


def test_what_comes_late_for_results_that_are_gone_is_let_go(window):
    first, other = _cells("print('a')", "late(1, 'b'); late(7, 'c'); late(3, 'd')")
    window.run(first)
    window.run(first)
    window.run(other)
    assert _text(first) == "a\n" and _text(other) == "d"
    first["outputs"] = []  # cleared by the user
    (again,) = _cells("late(2, 'e')")
    window.run(again)
    assert first["outputs"] == []


def test_results_cleared_for_what_comes_next_stay_until_it_comes(window):
    (cell,) = _cells("for n in range(5):\n    clear(wait=True)\n    print(n)\nclear(wait=True)")
    window.run(cell)
    assert _text(cell) == "4\n"


def test_a_cell_that_prints_a_lot_does_not_flood(window):
    (cell,) = _cells("for n in range(20000): print(n)")
    window.run(cell)
    assert _text(cell).splitlines()[-1] == "19999"


def test_a_program_that_cannot_start_is_said(tmp_path):
    window = Window(tmp_path, ["/nowhere/python"])
    window.run(*_cells("1"))
    assert "does not start" in window.session.trouble


def test_what_a_kernel_says_just_before_it_ends_is_told():
    changes = []
    posted = []
    session = Session(lambda hear: heard.append(hear) or types.SimpleNamespace(stop=lambda: None), posted.append, lambda: changes.append(session.missing))
    heard = []
    session.run(_cells("1"))
    heard[0]({"say": "missing", "package": "ipykernel"})
    heard[0]({"say": "ended", "why": ""})  # both before the window looks
    for call in posted:
        call()
    assert changes[-1] == "ipykernel"


def test_why_a_kernel_ended_is_what_it_said_last(tmp_path):
    window = Window(tmp_path, [sys.executable, "-c", "raise SystemExit('no memory left')"])
    window.run(*_cells("1"))
    assert window.session.trouble == "The kernel has ended: no memory left"


@pytest.mark.parametrize("line", [b"x\n", b"[]\n", b'{"say": 1}\n', b'{"say": "count"}\n', b'{"say": "count", "count": true}\n', b'{"say": "rm"}\n'])
def test_what_is_not_the_helpers_language_is_left_out(line):
    assert understood(line) is None


# The helper itself, with stand-ins for ipykernel and jupyter_client that behave as jupyter_client 8 does.
_MANAGER = """
import queue
class Client:
    def __init__(self): self.io, self.shell, self.stdin, self.n = queue.Queue(), queue.Queue(), queue.Queue(), 0
    def start_channels(self): pass
    def wait_for_ready(self, timeout=None): print("noise on the output")
    def get_stdin_msg(self, timeout): return self.stdin.get_nowait()
    def input(self, text): self.io.put({"msg_type": "stream", "parent_header": {"msg_id": "1"}, "content": {"name": "stdout", "text": text}}); self.shell.put({"parent_header": {"msg_id": "1"}})
    def execute(self, code, allow_stdin=None, silent=False, **_):
        if silent:  # what is no cell
            self.shell.put({"parent_header": {"msg_id": "aside"}, "content": {"status": "ok"}})
            return "aside"
        assert allow_stdin
        self.n += 1
        me = {"msg_id": str(self.n)}
        say = lambda kind, parent=me, **content: self.io.put({"msg_type": kind, "parent_header": parent, "content": content})
        say("stream", {}, name="stdout", text="somebody else's")
        say("status", execution_state="busy")
        say("execute_input", code=code, execution_count=self.n)
        if code == "loop": return "1"
        if code == "ask":
            for parent in ({"msg_id": "other"}, me): self.stdin.put({"msg_type": "input_request", "parent_header": parent, "content": {"prompt": parent["msg_id"] + "?", "password": False}})
            return me["msg_id"]
        if code == "draw":
            shown = dict(data={"text/plain": "0"}, metadata={}, transient={"display_id": "bar"})
            say("display_data", **shown); say("update_display_data", **shown); say("update_display_data", data={}, metadata={}, transient={})
            say("status", execution_state="idle")
            return me["msg_id"]
        if code == "die": Manager.alive = False; return me["msg_id"]
        if code == "lost": self.shell.put({"parent_header": me}); return me["msg_id"]
        say("stream", name="stdout", text=code)
        say("comm_open", data={})
        say("status", execution_state="idle")
        return me["msg_id"]
    def get_iopub_msg(self, timeout): return self.io.get(timeout=timeout)
    def get_shell_msg(self, timeout): return self.shell.get_nowait()
class Manager:
    alive = has_kernel = True
    def __init__(self, kernel_name, kernel_spec_manager, transport=None, connection_file=None):
        assert kernel_spec_manager.kernel_dirs == []
        if kernel_name != "python3": print("told", kernel_spec_manager.get_kernel_spec(kernel_name).argv, file=__import__("sys").stderr)
    def start_kernel(self, cwd): pass
    def client(self): self.one = Client(); return self.one
    def is_alive(self): return Manager.alive
    def interrupt_kernel(self): self.one.shell.put({"parent_header": {"msg_id": "1"}})
    def shutdown_kernel(self, now): assert now; open("shut", "w").close()
KernelManager = Manager
"""


@pytest.fixture
def helper(tmp_path):
    """Its Python finds the stand-ins by PYTHONPATH, so without -I here."""
    package = tmp_path / "there" / "jupyter_client"
    package.mkdir(parents=True)
    (package.parent / "ipykernel.py").touch()
    (package / "__init__.py").touch()
    (package / "manager.py").write_text(_MANAGER)
    (package / "kernelspec.py").write_text(
        "class KernelSpec:\n    def __init__(self, **told): self.__dict__ = told\n"
        "class KernelSpecManager:\n    def __init__(self, kernel_dirs): self.kernel_dirs = kernel_dirs\n"
    )
    process = subprocess.Popen(
        [sys.executable, str(HELPER)], cwd=tmp_path, env={**os.environ, "PYTHONPATH": str(package.parent)}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    yield process
    process.stdin.close()
    process.wait(10)
    process.stdout.close()
    assert (tmp_path / "shut").exists()


def _ask(process, **what):
    process.stdin.write(json.dumps(what) + "\n")
    process.stdin.flush()


def _said(process, last):
    told = []
    while not told or told[-1]["say"] != last:
        told.append(json.loads(process.stdout.readline()))
    return told


def test_the_helper_passes_on_what_the_cell_gives_and_nothing_else(helper):
    _said(helper, "ready")
    _ask(helper, do="run", code="print")
    assert _said(helper, "done") == [
        {"say": "count", "count": 1},
        {"say": "output", "output": {"output_type": "stream", "name": "stdout", "text": "print"}},
        {"say": "done"},
    ]


def test_the_helper_interrupts_notices_a_lost_end_and_a_death(helper):
    _said(helper, "ready")
    _ask(helper, do="run", code="loop")
    _said(helper, "count")
    _ask(helper, do="interrupt")
    _said(helper, "done")
    _ask(helper, do="run", code="lost")
    _said(helper, "done")
    _ask(helper, do="run", code="die")
    _said(helper, "died")


def test_the_helper_asks_once_and_gives_the_answer(helper):
    _said(helper, "ready")
    _ask(helper, do="answer", text="nobody asked")
    _ask(helper, do="run", code="ask")
    assert _said(helper, "ask")[-1] == {"say": "ask", "prompt": "1?", "password": False}
    _ask(helper, do="answer", text="Ana")
    assert {"say": "output", "output": {"output_type": "stream", "name": "stdout", "text": "Ana"}} in _said(helper, "done")


def test_the_helper_names_what_is_drawn_again(helper):
    _said(helper, "ready")
    _ask(helper, do="run", code="draw")
    shown = {"output_type": "display_data", "data": {"text/plain": "0"}, "metadata": {}}
    assert _said(helper, "done")[1:-1] == [{"say": "output", "output": shown, "display": "bar"}, {"say": "update", "output": shown, "display": "bar"}]


def test_a_python_without_ipykernel_says_so(tmp_path):
    done = subprocess.run([sys.executable, "-I", "-S", str(HELPER)], input=b"", cwd=tmp_path, capture_output=True, timeout=20)
    assert json.loads(done.stdout)["say"] == "missing" and json.loads(done.stdout)["package"] == "ipykernel"


@pytest.fixture
def real(tmp_path):
    """The window with a real kernel: this Python's, or the one CANDIDE_KERNEL_PYTHON names."""
    python = os.environ.get("CANDIDE_KERNEL_PYTHON", "")
    if not python:
        pytest.importorskip("ipykernel")
    window = Window(tmp_path, [python or sys.executable, "-I", str(HELPER)])
    yield window
    window.session.stop()
    window.kernels[0]._process.wait(10)


def test_a_real_kernel(real):
    window = real
    first, second, slow = _cells("x = 6\nprint('hello')", "x * 7", "import time\ntime.sleep(60)")
    window.run(first, second)
    assert _text(first) == "hello\n"
    assert [output.get("data", output) for output in second["outputs"]] == [{"text/plain": ["42"]}]
    window.session.run([slow])
    window.until(lambda: slow["execution_count"] == 3)
    window.session.interrupt()
    window.until(lambda: not window.session.busy)
    assert slow["outputs"][0]["ename"] == "KeyboardInterrupt"


def test_a_real_kernel_shows_the_pictures_of_qt(real):
    window = real
    has_qt, image, empty, names = _cells(
        "try:\n    from PySide6.QtGui import QImage\nexcept ImportError:\n    print('none')",
        "picture = QImage(3, 2, QImage.Format.Format_RGB32)\npicture.fill(255)\npicture", "QImage()", "'_candide' in globals()",
    )
    window.run(has_qt)
    if has_qt["outputs"]:
        pytest.skip("the kernel has no PySide6")
    window.run(image, empty, names)
    assert base64.b64decode("".join(image["outputs"][0]["data"]["image/png"]))[:8] == b"\x89PNG\r\n\x1a\n"
    assert list(empty["outputs"][0]["data"]) == ["text/plain"]  # nothing to draw
    assert names["outputs"][0]["data"]["text/plain"] == ["False"]


def test_a_real_kernel_imports_the_package_that_was_built_before_its_sources(tmp_path, monkeypatch):
    python = os.environ.get("CANDIDE_KERNEL_PYTHON", "")
    if not python:
        pytest.importorskip("ipykernel")
    for folder, said in ((tmp_path, "sources"), (tmp_path / "build", "built")):
        (folder / "demo").mkdir(parents=True)
        (folder / "demo" / "__init__.py").write_text(f"SAID = {said!r}\n", encoding="utf-8")
    built = str(tmp_path / "build")
    window = Window(tmp_path, [python or sys.executable, "-I", str(HELPER)], {"PYTHONPATH": built, "CANDIDE_BUILT": built})
    try:
        (cell,) = _cells("import demo\nprint(demo.SAID)")
        window.run(cell)
        assert _text(cell) == "built\n" and cell["execution_count"] == 1
    finally:
        window.session.stop()
        window.kernels[0]._process.wait(10)


_WORK = """
def work(seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end: pass
"""


def _profiled(window, cell, out):
    window.session.profile(cell, str(out))
    window.until(lambda: not window.session.busy)
    return profiles.read(out.read_text(), "cell", unit="s", per_unit=1e6, threads=True)


def test_what_a_thread_prints_once_the_cells_have_ended_is_kept(real):
    """Python threads do not know their cell: as in Jupyter, it is the last one that ran."""
    code = "import threading, time\n\ndef later():\n    time.sleep(2)\n    print('late')\n\nthreading.Thread(target=later).start()"
    first, second = _cells(code, "print('second')")
    real.run(first, second)
    real.until(lambda: "late\n" in _text(second))
    assert (_text(first), _text(second)) == ("", "second\nlate\n")


def test_a_cell_is_profiled_in_its_kernel(real, tmp_path):
    first, cell, names = _cells("import threading, time" + _WORK, "y = 1\nwork(0.6)\ntime.sleep(0.2)", "y, [n for n in dir() if 'candide' in n or 'here' in n]")
    real.run(first)
    profile = _profiled(real, cell, tmp_path / "out.folded")
    stacks = {tuple(function for function in stack) for stack, _ in profile.stacks}
    assert {stack[:2] for stack in stacks} == {("MainThread", "In[2]")}
    (work,) = [row for row in profile.rows if row.function.name == "work"]
    assert work.total == pytest.approx(0.6, abs=0.2) and (work.function.path, work.function.line) == ("In[1]", 2)
    assert profile.total == pytest.approx(0.8, abs=0.3)
    real.run(names)
    assert names["execution_count"] == 3 and "".join(names["outputs"][0]["data"]["text/plain"]) == "(1, [])"


def test_threads_a_profiled_cell_starts_count_and_the_kernels_do_not(real, tmp_path):
    code = "import threading, time" + _WORK + "one = threading.Thread(target=work, args=(0.4,), name='mine')\none.start()\none.join()\n1 / 0"
    (cell,) = _cells(code)
    profile = _profiled(real, cell, tmp_path / "out.folded")
    assert cell["outputs"][0]["ename"] == "ZeroDivisionError"
    assert {stack[0] for stack, _ in profile.stacks} == {"MainThread", "mine"}


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs fork")
def test_the_processes_a_profiled_cell_starts_are_noted_and_later_ones_are_not(real, tmp_path):
    pool = "with multiprocessing.get_context('fork').Pool(2) as pool: pool.map(work, [{0}, {0}])\n"
    another = "subprocess.run([sys.executable, '-c', 'import time; end = time.time() + 0.6\\nwhile time.time() < end: pass'])\n"
    first, cell, after = _cells(
        "import multiprocessing, os, subprocess, sys, time\nbefore = dict(os.environ)" + _WORK,
        pool.format(0.6) + another,
        pool.format(0.1) + "dict(os.environ) == before",
    )
    real.run(first)
    out, folder = tmp_path / "out.folded", tmp_path / "out.folded.processes"
    _profiled(real, cell, out)
    noted = set(folder.iterdir())
    text, said = with_processes(out.read_text(), folder)
    profile = profiles.read(text, "cell", unit="s", per_unit=1e6, threads=True)
    assert said == "with 3 processes it started, whose times add up"
    (work,) = [row for row in profile.rows if row.function.name == "work"]
    assert work.total == pytest.approx(1.2, abs=0.4) and (work.function.path, work.function.line) == ("In[1]", 3)
    theirs = [stack for stack, _ in profile.stacks if stack[0] == "3 processes it started"]
    assert "<string>" in {stack[1] for stack in theirs} and not any("ipykernel" in str(stack) for stack in theirs)
    real.run(after)
    assert "".join(after["outputs"][0]["data"]["text/plain"]) == "True" and set(folder.iterdir()) == noted


@pytest.mark.skipif(os.name != "posix", reason="Windows' kernels speak through ports")
def test_a_real_kernel_speaks_where_only_the_user_can_listen(real):
    (cell,) = _cells("from ipykernel.connect import get_connection_info, get_connection_file\nprint(get_connection_info(unpack=True)['transport'], get_connection_file())")
    real.run(cell)
    kind, _, file = _text(cell).strip().partition(" ")
    folder = pathlib.Path(file).parent
    assert kind == "ipc" and folder.stat().st_mode & 0o777 == 0o700
    real.session.stop()
    real.kernels[0]._process.wait(20)
    assert not folder.exists()
