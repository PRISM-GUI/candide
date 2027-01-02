"""The command palette: the quick-open popup with a query starting with ">"."""

import functools
import re

import prism

from candide.core.commands import CommandInfo

PROMPT = ">"
_WIDTH = 160

# Commands without a menu item that are for the user too; the others are found by their own name.
IN_WORDS = {
    "language.choose_server": "Language: Choose Language Server…",
    "language.install_server": "Language: Install Language Server…",
    "language.update_servers": "Language: Update Language Servers",
    "window.update_syntax": "Language: Update the Colours of the Code",
    "window.neovim_keys": "Edit: Neovim Keys On or Off",
    "debug.toggle_inline_values": "Debug: Show or Hide Values in the Code",
    "tests.find": "Run: Look for Tests",
}
# What else people call the item of that name.
_ALSO = {
    "Check the Code": "lint linter clang-tidy clippy vet static analysis",
    "Check the Changes as a Commit": "pre-commit hooks lint",
    "Find Memory Errors\u2026": "asan ubsan tsan sanitizer valgrind memcheck leak use after free data race threads undefined",
    "Prove Assertions": "formal verification sby symbiyosys cover psl property vhdl verilog",
    "New Test Bench": "testbench simulation write vhdl verilog",
    "Terminal With Its Environment": "meson devenv shell path library",
    "Compare Build Folders…": "options difference diff",
    "Show Structure Layout": "struct class size sizeof padding alignment offset cache line pahole",
    "Settings…": "preferences options theme dark light font size indent tab keys keyboard shortcuts",
    "Commit of This Line": "blame annotate author who",
    "Show Value as Table": "debug plot array data frame variable numpy pandas vector",
    "Manual Page": "man documentation libc posix system call",
    "Show Memory": "debug hexadecimal bytes dump raw pointer",
    "Stop When It Changes": "debug watchpoint data breakpoint variable modified",
    "Open a Crash…": "debug core dump coredump segfault segmentation fault post mortem",
    "Types and Argument Names": "inlay hints parameters",
    "Who Wrote Each Line": "blame annotate author commit",
    "Choose Python Environment…": "interpreter venv conda",
    "Python Environment…": "interpreter venv conda packages pip",
    "Switch Code/Test": "go to tests of this file implementation unit",
    "Go to Implementation": "overrides overridden subclasses derived abstract virtual",
    "Go to Type Definition": "class of this variable",
    "Extract Variable": "refactor introduce constant local",
    "Extract Function": "refactor extract method",
    "Inline Variable": "refactor replace by its value remove",
    "Document the Function": "docstring doxygen jsdoc comment numpydoc parameters",
    "Run Cell": "jupyter script interactive",
    "Debug Cell": "breakpoint step jupyter script",
    "Save as a Notebook": "export convert ipynb jupyter",
    "Save as a Python Script": "export convert notebook ipynb py",
    "Run Selected Lines": "jupyter console execute interactive cell",
    "Send Request": "http rest api curl web service call",
    "Terminal": "shell bash",
    "New Terminal": "shell bash",
    "Set Up Tools…": "install",
    "Move Tab to the Other Side": "split editor beside",
    "Open as Log": "logs entries errors levels",
    "Compare With…": "diff",
    "Compare With Clipboard": "diff paste",
    "Review Uncommitted Changes": "diff git",
    "Set changes aside…": "stash",
    "Go to File…": "open file quick open",
    "Toggle Comment": "uncomment",
    "Copy GitHub Link": "permalink share url",
    "Misspelt Words": "spell check spelling typo",
    "Misspelt Words of the Project": "spell check spelling typo",
    "Insert Snippet\u2026": "template abbreviation keep selection",
    "My Commands\u2026": "tasks scripts custom",
    "Function Headers at the Top": "sticky scroll lines context",
    "Indentation Lines": "indent guides vertical",
    "Show Definition Here": "peek quick look preview",
    "Last Edit": "where was i go back last change",
    "Spaces and Tabs": "whitespace invisible characters render",
    "Text Suggested as You Type": "inline ai completion ghost copilot autocomplete model",
    "Go to Matching Bracket": "brace parenthesis pair",
    "Select to Matching Bracket": "brace parenthesis pair",
    "Notes Left in the Code": "todo fixme hack",
    "Upper Case": "capitals uppercase",
    "Lower Case": "lowercase",
    "Search": "find in files",
    "Find in Files…": "search grep",
    "Replace in Files…": "search substitute rename",
    "Files": "explorer project tree",
    "Zoom In": "font bigger larger",
    "Zoom Out": "font smaller",
    "Find References": "usages uses callers",
    "Profile File": "performance slow",
    "What Fills a Program\u2026": "size flash ram memory map bloat",
    "Stack of a Program\u2026": "depth overflow task",
    "Time It\u2026": "benchmark bench how fast speed duration hyperfine compare commit faster slower",
    "Show Its Window\u2026": "prism preview gui screenshot picture interface",
    "Problems": "errors warnings diagnostics",
}
_SHORTCUT = re.compile(r"  \([^()]*\)$")


def runnable(infos: list[CommandInfo]) -> list[CommandInfo]:
    """The commands a palette can run: those needing no argument."""
    return [info for info in infos if not info.schema.get("required")]


def command_query(query: str) -> str | None:
    """The command search in `query`, or None when it searches files."""
    return query[len(PROMPT) :] if query.startswith(PROMPT) else None


def _name(label: str) -> str:
    """Without what a command says of itself, long enough to hold any letters."""
    return label.partition(" — ")[0]


def _words(label: str) -> str:
    """What it is searched by: its name, and what else people call it."""
    name = _name(label)
    return f"{name} {_ALSO.get(_SHORTCUT.sub('', name).partition(': ')[2], '')}".lower()


def matching(labels: list[str], search: str) -> list[str]:
    """The labels with every word of `search` in them, in their order, those that start so first, then those where a
    word does; those known by another word last; with none, those with its letters."""
    words = search.lower().split()
    found = [label for label in labels if all(word in _words(label) for word in words)]
    if words and not found:
        return [label for label, _score in prism.fuzzy_rank(labels, "".join(words), limit=len(labels), key=_name)]
    return sorted(found, key=functools.partial(_distance, words))


def _distance(words: list[str], label: str) -> tuple[int, int]:
    name = _name(label).lower()
    starts = lambda text: all(re.search(rf"\b{re.escape(word)}", text) for word in words)
    if words and name.rpartition(": ")[2].startswith(" ".join(words)):
        return 0, len(name)  # "Save" before "Save All"
    return (1 if starts(name) else 2 if starts(_words(label)) else 3), 0


def label(info: CommandInfo, key: str = "") -> str:
    if info.name in IN_WORDS:
        return f"{IN_WORDS[info.name]}  ({key})" if key else IN_WORDS[info.name]
    first = info.doc.strip().splitlines()[0] if info.doc.strip() else ""
    text = f"{info.name} — {first}" if first else info.name
    return f"{text}  ({key})" if key else text


def summary(result) -> str:
    """One status-bar line for what a command returned."""
    if result is None:
        return "done"
    if isinstance(result, list):
        if not result:
            return "no results"
        return f"{len(result)} result{'s' if len(result) > 1 else ''}"
    lines = str(result).splitlines()
    line = lines[0] if lines else ""
    return line if len(line) <= _WIDTH else line[: _WIDTH - 1] + "…"
