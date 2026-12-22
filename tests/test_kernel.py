import threading
import time

import pytest

from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.panels import Panels
from candide.core.workspace import Workspace
from candide.kernel import Kernel


def _core(tmp_path):
    workspace = Workspace(tmp_path)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    return Core(
        workspace,
        documents,
        CodeModel(documents),
        Facts(None),
        Panels(),
        Commands(),
        languages,
    )


@pytest.fixture
def kernel(tmp_path):
    core = _core(tmp_path)
    core.commands.command("demo.add")(lambda a, b=1: a + b)
    instance = Kernel(core)
    instance.start()
    yield instance
    instance.stop()


@pytest.mark.timeout(30)
def test_a_cell_runs_a_command(kernel):
    assert kernel.execute("run('demo.add', a=2)").result == "3"


@pytest.mark.timeout(30)
def test_output_is_captured(kernel):
    assert kernel.execute("print('hi')").stdout == "hi\n"


@pytest.mark.timeout(30)
def test_an_error_is_reported_not_raised(kernel):
    cell = kernel.execute("1/0")

    assert cell.error is not None
    assert "ZeroDivisionError" in cell.error


@pytest.mark.timeout(30)
def test_interrupt_stops_a_long_cell(kernel):
    outcomes = []
    worker = threading.Thread(
        target=lambda: outcomes.append(kernel.execute("while True: pass")),
        daemon=True,
    )
    worker.start()
    time.sleep(0.5)

    started = time.monotonic()
    kernel.interrupt()
    worker.join(2)

    assert time.monotonic() - started < 2
    assert not worker.is_alive()
    assert kernel.execute("1+1").result == "2"


@pytest.mark.timeout(30)
def test_completion_offers_core(kernel):
    assert "core" in kernel.complete("co", 2)


@pytest.mark.timeout(30)
def test_interrupt_on_an_idle_kernel_does_not_kill_it(kernel):
    kernel.interrupt()
    time.sleep(0.1)

    assert kernel.execute("1+1").result == "2"


@pytest.mark.timeout(30)
def test_another_threads_print_is_not_captured(kernel):
    started = threading.Event()
    printed = threading.Event()
    kernel._shell.user_ns["started"] = started
    kernel._shell.user_ns["printed"] = printed

    def noise():
        started.wait(5)
        print("OTHER-THREAD")
        printed.set()

    worker = threading.Thread(target=noise)
    worker.start()
    try:
        cell = kernel.execute("started.set()\nprinted.wait(10)")
    finally:
        worker.join(5)

    assert printed.is_set()
    assert "OTHER-THREAD" not in cell.stdout


@pytest.mark.timeout(30)
def test_the_value_is_the_result_and_is_not_printed_too(kernel):
    cell = kernel.execute("6 * 7")
    assert cell.result == "42"
    assert cell.stdout == ""


@pytest.mark.timeout(30)
def test_help_on_an_object_prints_into_the_cell_instead_of_a_pager(kernel):
    cell = kernel.execute("help(len)", timeout=10)
    assert "len(obj" in cell.stdout


@pytest.mark.timeout(30)
def test_interactive_help_does_not_wait_for_the_terminal(kernel):
    cell = kernel.execute("help()", timeout=10)
    assert cell.error is None


@pytest.mark.timeout(30)
def test_input_ends_at_once_since_the_console_has_no_stdin(kernel):
    cell = kernel.execute("input('name? ')", timeout=10)
    assert cell.error is not None and "EOFError" in cell.error


@pytest.mark.timeout(30)
def test_a_question_mark_shows_the_object_help_in_the_cell(kernel):
    cell = kernel.execute("len?", timeout=10)
    assert "Return the number of items" in cell.stdout


def test_the_shell_uses_the_dark_terminal_colour_scheme(kernel):
    assert kernel._shell.colors.lower() == "linux"


def test_the_console_leaves_the_users_ipython_history_alone(tmp_path, monkeypatch):
    """Two windows opening that file at once made IPython take it for corrupt and move it away."""
    monkeypatch.setenv("IPYTHONDIR", str(tmp_path / "ipython"))
    kernel = Kernel(_core(tmp_path))
    kernel.start()
    try:
        assert kernel.execute("6 * 7").result == "42"
    finally:
        kernel.stop()
    assert not list(tmp_path.rglob("history*.sqlite*"))
