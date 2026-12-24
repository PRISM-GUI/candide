import pytest

from candide.agents.preamble import preamble
from candide.core.commands import CommandInfo
from candide.core.core import open_workspace

HINTS = {
    "meson": (
        "Configure, build and test with the meson.* tools, not by running meson or ninja "
        "yourself: their results show in the user's Build panel."
    ),
    "diagram": (
        "To show a design, draw it with diagram.show (Mermaid: flowchart, class, "
        "sequence, state, entity diagram or mindmap): it opens "
        "in an editor tab, shown again under the same name it redraws that tab, a new name opens "
        'another, so give yours a distinct name. Link boxes to code with click Id "path#symbol". '
        "Then look at it with diagram.picture and redraw what reads badly."
    ),
    "graph": (
        "To find callers, callees or a module's dependencies, ask the graph.* tools before "
        "searching text."
    ),
    "git": "Leave commits to the user unless asked.",
}


def _command(name, doc="Does a thing.", mutating=False):
    return CommandInfo(name, doc, mutating, {})


def test_the_preamble_opens_with_candides_mcp_tools():
    first = preamble([_command("git.status")], "folder").splitlines()[0]

    assert "Candide" in first and "MCP" in first and "candide" in first


def test_every_command_name_appears_with_the_first_sentence_of_its_doc():
    commands = [
        _command(
            "meson.build",
            "Restart the thing: via A\nwhen possible. More.\n\nSecond paragraph.",
        ),
        _command("git.commit", "Commit the staged changes."),
    ]

    text = preamble(commands, "folder")

    for command in commands:
        assert command.name in text
    assert "- meson.build: Restart the thing: via A when possible." in text
    assert "More." not in text and "Second paragraph." not in text
    assert "## meson" in text and "\n\n## git" in text


def test_commands_whose_names_say_enough_share_a_line():
    text = preamble([_command("python.packages", "Lists them."), _command("python.add_package", "Adds one.", mutating=True)], "folder")
    assert "## python\npython.packages, python.add_package (asks the user)\nNote:" in text


def test_mutating_commands_are_marked_after_their_summary():
    commands = [
        _command("git.commit", "Commit the staged changes.", mutating=True),
        _command("git.status", "Show the status."),
    ]

    text = preamble(commands, "folder")

    assert "- git.commit: Commit the staged changes. (asks the user)" in text
    assert "- git.status: Show the status.\n" in text


@pytest.mark.parametrize("prefix, hint", HINTS.items())
def test_a_prefix_hint_appears_exactly_when_that_prefix_has_commands(prefix, hint):
    text = preamble([_command(f"{prefix}.example")], "folder")

    assert f"## {prefix}" in text
    assert f"Note: {hint}" in text
    for other_prefix, other_hint in HINTS.items():
        if other_prefix != prefix:
            assert other_hint not in text


def test_hints_are_absent_when_their_prefix_has_no_commands():
    text = preamble([_command("language.list")], "folder")

    for hint in HINTS.values():
        assert hint not in text


def test_the_worktree_sentence_appears_only_for_worktree():
    commands = [_command("git.status")]

    folder = preamble(commands, "folder")
    worktree = preamble(commands, "worktree")

    assert "own branch" not in folder.lower()
    assert "own branch" in worktree.lower()
    assert "merge" in worktree.lower()


def test_the_preamble_of_the_real_registry_stays_short(tmp_path):
    core = open_workspace(tmp_path)
    try:
        text = preamble(core.commands.list(), "folder")
    finally:
        core.close()

    assert len(text) < 7500  # each session pays for it


def test_a_worktree_session_is_told_meson_results_come_back_in_the_answer():
    text = preamble([_command("meson.build")], "worktree")

    assert "Build panel" not in text
    assert "tool's answer" in text


def test_without_tools_the_preamble_lists_none_and_says_so():
    text = preamble([_command("git.status")], "worktree", tools=False)

    assert "git.status" not in text and "## git" not in text
    assert "unavailable" in text
    assert "own branch" in text
