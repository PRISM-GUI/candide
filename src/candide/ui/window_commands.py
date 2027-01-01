"""What the palette, the kernel and agents can ask of the project's window. Registered once for a project: an
agent learns its tools when it starts, and windows come and go. Without a window each says so."""

from __future__ import annotations

import concurrent.futures
import contextvars
import functools
import inspect
from collections.abc import Callable

from candide.core.commands import CALLER
from candide.core.core import NO_WINDOW, Core, NoWindow
from candide.ui.git_window import GitSide
from candide.ui.interface_page import choose_release
from candide.ui.menus import SHOW_MEMORY, STOP_ON_CHANGE
from candide.ui.new_project import NewProjectSide
from candide.ui.notebook_tools import NotebookTools
from candide.ui.symbol_graph_panel import register_commands
from candide.ui.tests_panel import TestsSide
from candide.ui.module_map_tab import ModuleMapSide
from candide.ui.trends_panel import TrendsSide
from candide.ui.window_tools import WindowTools

_MUTATING = frozenset(
    {
        "window.save",
        "window.write_cube_cmake",
        "window.choose_crate",
        "window.suggestions",
        "window.stage_lines",
        "window.discard_lines",
        "window.run_file",
        "window.run_target",
        "window.my_commands",
        "window.profile_file",
        "window.profile_target",
        "window.profile_running",
        "window.program_sizes",
        "window.program_stack",
        "window.show_window",
        "window.simulate",
        "window.find_memory_errors",
        "window.prove",
        "window.new_bench",
        "window.debug_file",
        "window.debug_target",
        "window.debug_running",
        "window.show_value",  # it runs what is selected in the paused program
        "window.show_memory",
        "window.show_instructions",
        "window.stop_on_change",
        "window.open_crash",
        "window.blocks",  # it runs a design in Python
        "window.show_assembly",  # it runs the compiler the project names
        "window.terminal",  # it may start a shell
        "window.new_terminal",
        "window.run_test_at_cursor",
        "window.debug_test_at_cursor",
        "window.update_syntax",
        "window.neovim_keys",  # it runs the user's Neovim, and takes the keyboard
        "review.keep",
        "review.drop",
        "review.keep_all",
        "review.next_file",  # it says the user has seen a file
    }
)

# What it sends is in the window by then, not in the question the user would answer.
_USERS_ONLY = {"window.send_request": "http.send sends a request for an agent, and asks the user with its address"}

_PATIENCE = 10.0  # seconds
_NOTES = {"window.waves": "wv_note", "window.chip": "ch_note", "window.blocks": "bl_note"}  # where the tab of a command says why it is empty


def _of_python(act: Callable) -> Callable:
    def run(window) -> None:
        if window._python is None:
            window.status.value = "No Python environment is managed here: the folder has to be trusted"
        else:
            act(window._python)

    return run


# Each hands itself to the window's logic thread, and does not wait: what it does, and its doc.
_POSTED = {
    "window.save": (lambda w: w._save(), "Saves the shown file."),
    "window.go_to_file": (lambda w: w._quick.show(), "Opens Go to File."),
    "window.settings": (lambda w: w._settings.show(), "Opens the settings and the keys."),
    "window.go_to_definition": (
        lambda w: w._going.go_to_definition(),
        "Goes to the definition of the symbol at the caret.",
    ),
    "window.run_file": (
        lambda w: w._runs.file(),
        "Runs the shown file with its language's run command.",
    ),
    "window.send_request": (
        lambda w: w._http.send_shown(),
        "Sends the request the caret is in, of the shown `.http` file, and shows its answer beside the code.",
    ),
    "window.set_up": (lambda w: w._setup.show(), "Shows the tools in use and what is missing."),
    "window.python_environment": (
        _of_python(lambda python: python.show()),
        "Opens the Python environment's form.",
    ),
    "window.choose_python_environment": (
        _of_python(lambda python: python.choose()),
        "Picks the Python environment of the project, among those there are.",
    ),
    "window.wrap_lines": (lambda w: w._toggle_wrap(), "The shown file's long lines go on in the next row, or not."),
    "window.code_hints": (
        lambda w: w.switch("code_hints"),
        "Shows types and the names of arguments within the code, as the language server knows them, or not.",
    ),
    "window.kept_headers": (
        lambda w: w.switch("kept_headers"),
        "Keeps the first lines of the class, the function and the loops one reads at the top of the editor, or not.",
    ),
    "window.indent_guides": (lambda w: w.switch("indent_guides"), "Shows the steps of the indentation as thin lines, or not."),
    "window.suggestions": (lambda w: w._suggestions.switch(), "Shows what the user's model server would write next, or not."),
    "window.spaces_shown": (lambda w: w.switch("spaces_shown"), "Shows spaces as dots and tabs as arrows, or not."),
    "window.show_in_pdf": (lambda w: w._papers.show_line(), "Shows where the caret's line of a LaTeX paper is in its PDF."),
    "window.spelling": (lambda w: w._spelling.switched(), "Underlines misspelt words, or not."),
    "window.misspelt_words": (lambda w: w._spelling.list_all(), "Lists the misspelt words of the project's files in the Search panel."),
    "window.authors": (
        lambda w: w._of_git(lambda git: git.authors.toggle()),
        "Shows who wrote each line, and when, left of the line numbers, or not.",
    ),
    "window.neovim_keys": (
        lambda w: w._neovim.toggle(),
        "Turns Neovim keys on or off: the user's own Neovim then edits the text.",
    ),
    "window.zoom_in": (lambda w: w._settings.zoom(1), "Everything in the window a step larger."),
    "window.zoom_out": (lambda w: w._settings.zoom(-1), "Everything in the window a step smaller."),
    "window.zoom_reset": (lambda w: w._settings.zoom(0), "Everything in the window at its usual size."),
    "window.terminal": (lambda w: w._terminals.toggle(), "Shows or hides the Terminal panel."),
    "window.new_terminal": (lambda w: w._terminals.new(), "Opens a new shell in the Terminal panel."),
    "window.reset_layout": (lambda w: w._kept_layout.reset_layout(), "Folds every tool panel away on its side of the window."),
    "window.module_map": (lambda w: w._show_module_map(), "Shows which folders and files of the project use which."),
    "window.show_assembly": (
        lambda w: w._assembly.show(),
        "Shows, beside the C or C++ file, the assembly of its selected lines or of the function at the caret.",
    ),
    "window.trends": (lambda w: w._show_trends(), "Shows the charts of the kept builds, tests and snapshots."),
    "window.waves": (lambda w: w._waves.show(), "Shows the waves of the last simulation."),
    "window.start": (lambda w: w._start.show(), "Opens the start page: what the project has, what to do in it, the files opened last."),
    "window.chip": (lambda w: w._chip.show(), "Shows where the last build put the FPGA design on the chip, and its slowest path."),
    "window.blocks": (lambda w: w._blocks.show(), "Shows the FPGA design as a diagram: its modules and the wires between them."),
    "window.simulate": (lambda w: w._waves.simulate(), "Runs the shown file's test bench, else the last one, and shows its waves."),
    "window.find_memory_errors": (
        lambda w: w._watched_runs.choose(),
        "Runs the tests, or a program, watched for wrong uses of memory and data races: picks what.",
    ),
    "window.prove": (lambda w: w._waves.prove(), "Proves the assertions of the shown file's modules, else of all, and shows the waves that break one."),
    "window.new_bench": (lambda w: w._waves.new_bench(), "Writes a first test bench for the shown file's module, and opens it."),
    "window.run_target": (
        lambda w: w._runs.choose_target(),
        "Builds an executable target of the build folder and runs it: picks one.",
    ),
    "window.my_commands": (
        lambda w: w._own_commands.choose(),
        "Picks one of the commands the user keeps for this project, and runs it; or asks for a new one.",
    ),
    "window.run_options": (
        lambda w: w._runs.show(),
        "Asks how the shown file or a target runs: its arguments, variables, folder, in a terminal or not.",
    ),
    "window.profile_file": (
        lambda w: w._profile.profile_file(),
        "Runs the shown Python file and shows where its time went.",
    ),
    "window.profile_target": (
        lambda w: w._profile.choose_target(),
        "Builds an executable target of the build folder, runs it and shows where its time went: picks one.",
    ),
    "window.profile_running": (
        lambda w: w._profile.choose_program(),
        "Notes for ten seconds where the time of a program that runs already goes: picks one.",
    ),
    "window.program_sizes": (
        lambda w: w._profile.choose_sizes(),
        "Builds a program of the build folder and shows what fills it, by file and by name: picks one.",
    ),
    "window.program_stack": (
        lambda w: w._profile.choose_stack(),
        "Builds a program of the build folder and shows how deep its stack goes: picks one.",
    ),
    "window.show_window": (
        lambda w: w._window_tab.choose(),
        "Shows the window of a program made with PRISM beside its code, drawn again after each save: the shown Python file, or picks one.",
    ),
    "window.profile": (lambda w: w._profile.show(), "Shows the last profile: where a program's time went."),
    "window.run_test_at_cursor": (
        lambda w: w._on_tests(TestsSide.run_at_caret),
        "Runs the pytest test the caret is in.",
    ),
    "window.debug_test_at_cursor": (
        lambda w: w._on_tests(TestsSide.debug_at_caret),
        "Debugs the pytest test the caret is in.",
    ),
    "window.toggle_breakpoint": (
        lambda w: w._toggle_breakpoint(),
        "Toggles a breakpoint on the caret's line.",
    ),
    "window.code_notes": (lambda w: w._search.show_notes(), "Lists the project's TODO, FIXME and HACK notes in the Search panel."),
    "window.toggle_bookmark": (lambda w: w._bookmarks.toggle(), "Puts a bookmark on the caret's line, or takes it off."),
    "window.next_bookmark": (lambda w: w._bookmarks.go(1), "Goes to the next bookmark, in this file and then in the others."),
    "window.previous_bookmark": (lambda w: w._bookmarks.go(-1), "Goes to the bookmark before, in this file and then in the others."),
    "window.bookmarks": (lambda w: w._bookmarks.choose(), "Lists the project's bookmarks, to go to one."),
    "window.edit_breakpoint": (
        lambda w: w._debug.ask_breakpoint("condition"),
        "Asks for the condition of the breakpoint on the caret's line (empty clears it); makes the breakpoint when there is none.",
    ),
    "window.edit_hit_count": (
        lambda w: w._debug.ask_breakpoint("hit_condition"),
        "Asks for the hit count of the breakpoint on the caret's line, such as >= 3 (empty clears it).",
    ),
    "window.add_logpoint": (
        lambda w: w._debug.ask_breakpoint("log_message"),
        "Asks for the message a log point on the caret's line prints, with {expression} replaced by its value (empty makes it a plain breakpoint).",
    ),
    "window.debug_file": (
        lambda w: w._debug.debug_file(),
        "Debugs the shown file with its language's debug adapter.",
    ),
    "window.debug_target": (
        lambda w: w._debug.show_targets(),
        "Builds an executable target of the build folder and debugs it: picks one.",
    ),
    "window.debug_running": (
        lambda w: w._debug.show_running(),
        "Debugs a program that runs already: picks one. It goes on running afterwards.",
    ),
    "window.interface_changes": (
        choose_release,
        "Asks for a release, then shows what the library's public classes and functions became since, what breaks the code of others first.",
    ),
    "window.manual_page": (
        lambda w: w._go_chosen("Manual Page"),
        "Shows what `man` says of the function of C at the caret.",
    ),
    "window.show_value": (
        lambda w: w._debug.chosen("Show Value as Table"),
        "Shows the value of the name at the caret, in the paused program, as a table with a plot.",
    ),
    "window.show_memory": (
        lambda w: w._debug.chosen(SHOW_MEMORY),
        "Shows the bytes of the name at the caret, in the paused program, or of what it leads to.",
    ),
    "window.show_instructions": (
        lambda w: w._file_pages.open_instructions(),
        "Shows the instructions of the paused program round where it is, one a line, with the line of the code each comes from.",
    ),
    "window.stop_on_change": (
        lambda w: w._debug.chosen(STOP_ON_CHANGE),
        "Stops the paused program each time the value of the name at the caret changes; again to stop no more for it.",
    ),
    "window.open_crash": (
        lambda w: w._debug.chosen("Open a Crash\u2026"),
        "Shows where a program of the project crashed, from what is left of it: picks one.",
    ),
    "window.update_syntax": (
        lambda w: w._syntax.update_syntax(),
        "Downloads the newest KDE syntax definitions and colors with them.",
    ),
    "window.switch_branch": (
        lambda w: w._of_git(lambda git: git.branches.pick()),
        "Lists the project's git branches, the server's too: picks one to check out, or makes one.",
    ),
    "window.new_branch": (
        lambda w: w._of_git(lambda git: git.log.new_branch()),
        "Asks for the name of a new git branch, made from where the project is and checked out.",
    ),
    "window.line_commit": (
        lambda w: w._of_git(lambda git: git.blame.open_commit()),
        "Opens the commit that last changed the caret's line, in the Git panel's History tab.",
    ),
    "window.write_cube_cmake": (
        lambda w: w._cube.choose(),
        "Writes the CMake files of a project made with STM32CubeIDE or Keil uVision, so that Candide builds it, loads it and debugs it: picks which when there are several.",
    ),
    "window.choose_crate": (
        lambda w: w._crates.choose(),
        "Chooses which of the crates of a folder of Rust, each built alone, is built, from the next opening of the folder.",
    ),
    "window.commit_checks": (
        lambda w: w._commit_checks.choose(),
        "Checks the files changed since the last commit, or every file of the project, with pre-commit, as a commit would, and shows what it finds in the Problems: picks which.",
    ),
    "window.stage_lines": (
        lambda w: w._git.part_of_diff("Stage", "Unstage"),
        "In the shown diff of a changed file, stages the selected lines or the change at the caret; unstages them in a staged one.",
    ),
    "window.discard_lines": (
        lambda w: w._git.part_of_diff("Discard"),
        "In the shown diff of a changed file, takes back the selected lines or the change at the caret.",
    ),
    "review.keep": (
        lambda w: w._review.keep_at_caret(),
        "Keeps the agent's change at the caret of the shown review tab, or the next one below.",
    ),
    "review.drop": (
        lambda w: w._review.drop_at_caret(),
        "Drops the agent's change at the caret of the shown review tab, or the next one below.",
    ),
    "review.next": (
        lambda w: w._step_change(True),
        "Moves the caret of the shown review tab to the next change.",
    ),
    "review.previous": (
        lambda w: w._step_change(False),
        "Moves the caret of the shown review tab to the previous change.",
    ),
    "review.changes": (
        lambda w: w._review_own("changes"),
        "Shows what is not committed in the review tab, file by file.",
    ),
    "review.branch": (
        lambda w: w._review_own("branch"),
        "Shows what the branch changes since the main one in the review tab, file by file.",
    ),
    "review.next_talk": (
        lambda w: w._step_talk(True),
        "Goes to the next comment or open conversation of a pull request's review.",
    ),
    "review.previous_talk": (
        lambda w: w._step_talk(False),
        "Goes to the previous comment or open conversation of a pull request's review.",
    ),
    "review.move_talk": (
        lambda w: w._move_talk(),
        "Puts the conversation of a review under the changes, for a narrow window, or back beside them.",
    ),
    "review.next_file": (
        lambda w: w._next_review_file(),
        "Marks the file shown in a pull request's review as seen, and shows the next one that is not.",
    ),
    "review.keep_all": (
        lambda w: w._review.keep_all(),
        "Keeps every change of the reviewed agent session that does not conflict with the user's.",
    ),
}

# Each answers: the method, the part of the window it belongs to, and whether the user is asked first.
_ANSWERING = {
    "window.context": (WindowTools.context, lambda w: w._tools, False),
    "window.show_file": (WindowTools.show_file, lambda w: w._tools, False),
    "window.output": (WindowTools.output, lambda w: w._tools, False),
    "window.terminal_text": (WindowTools.terminal_text, lambda w: w._tools, True),
    "graph.show_modules": (ModuleMapSide.show_command, lambda w: w._modules, False),
    "notebook.cells": (NotebookTools.cells, lambda w: w._notebook_tools, False),
    "notebook.edit": (NotebookTools.edit, lambda w: w._notebook_tools, True),
    "notebook.run": (NotebookTools.run, lambda w: w._notebook_tools, True),
    "notebook.run_script": (NotebookTools.run_script, lambda w: w._notebook_tools, True),
    "notebook.variables": (NotebookTools.variables, lambda w: w._notebook_tools, True),  # a password that was typed may be among them
    "trends.charts": (TrendsSide.names, lambda w: w._trends, False),
    "trends.show": (TrendsSide.show_command, lambda w: w._trends, False),
    "trends.plot": (TrendsSide.plot_command, lambda w: w._trends, False),
    "git.propose_message": (GitSide.propose_message, lambda w: w._git, False),
    "project.new": (NewProjectSide.command, lambda w: w._new_project, True),
}


def window_action(name: str):
    """What the command `name` does to a window, given to it; None for a command that is not a window's."""
    return _POSTED.get(name, (None,))[0]


def register_window_commands(core: Core) -> None:
    """Once for a core; again does nothing."""
    if "window.stop" in {info.name for info in core.commands.list()}:
        return
    for name, (action, doc) in _POSTED.items():
        core.commands.command(name, mutating=name in _MUTATING)(_posting(core, name, action, doc, _USERS_ONLY.get(name, "")))
    for name, (method, owner, mutating) in _ANSWERING.items():
        core.commands.command(name, mutating=mutating)(_answering(core, method, owner))
    core.commands.command("window.stop")(_stopping(core))
    if core.symbol_graph is not None:
        register_commands(core, lambda: core.window._symbols if core.window is not None else None)


def _answer_of(window, name: str, act: Callable[[], object], doc: str) -> str:
    """For an agent, which does not see the window: what it says, or that it was asked."""
    answer: concurrent.futures.Future = concurrent.futures.Future()

    def run() -> None:
        try:
            answer.set_result(_said_by(window, name, act))
        except Exception as error:
            answer.set_exception(error)

    if not window._post(run, owed=True):
        return NO_WINDOW
    try:
        return answer.result(_PATIENCE) or f"Asked of the user's window, which goes on with it: {doc}"
    except concurrent.futures.TimeoutError:
        return "The user's window is busy: it does this once it is free"


def _said_by(window, name: str, act: Callable[[], object]) -> str:
    """What the action leaves in the status bar, or as the note of the tab it opens."""
    before, window.status.value = window.status.value, ""
    act()
    if said := window.status.value:
        return said
    window.status.value = before
    return getattr(window, _NOTES[name]).value if name in _NOTES else ""


def _posting(core: Core, name: str, action, doc: str, instead: str = ""):
    """`instead`: what an agent uses, when this is for the user alone."""

    def run() -> str | None:
        if instead and CALLER.get() is not None:
            return instead
        window = core.window
        if window is None:
            return NO_WINDOW
        asked_by = contextvars.copy_context()  # an agent's stays one: some commands refuse it
        act = functools.partial(asked_by.run, action, window)
        if CALLER.get() is None or core.on_ui_thread():
            return None if window._post(act) else NO_WINDOW
        return _answer_of(window, name, act, doc)

    run.__doc__ = doc
    return run


def _answering(core: Core, method, owner):
    def run(**arguments):
        window = core.window
        try:
            return NO_WINDOW if window is None else method(owner(window), **arguments)
        except NoWindow:  # it left meanwhile
            return NO_WINDOW

    signature = inspect.signature(method, eval_str=True)
    run.__signature__ = signature.replace(parameters=list(signature.parameters.values())[1:])
    run.__doc__ = method.__doc__
    return run


def _stopping(core: Core):
    def stop() -> str:
        """Stop the running program, the running tests, the debugged program and the build of a
        target, whichever is there."""
        answers = core.run_each(("run.stop", "tests.stop", "debug.stop", "micropython.cancel"))
        return "stopped" if "stopped" in answers else "Nothing is running"

    return stop
