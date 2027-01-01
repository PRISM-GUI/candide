import re
import subprocess

import pytest

from candide.agents.preamble import HINTS, TOOLS, Gained, gained, preamble
from candide.core.agents import load_agents
from candide.core.commands import CommandInfo, Commands
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.ui.window_commands import register_window_commands


def _command(name, doc="Does a thing.", mutating=False):
    return CommandInfo(name, doc, mutating, {})


def test_the_preamble_opens_with_candides_mcp_tools():
    first = preamble([_command("git.status")], "folder").splitlines()[0]

    assert "Candide" in first and "MCP" in first and "candide" in first


def test_each_group_names_its_commands_and_leaves_their_descriptions_to_the_tools():
    commands = [
        _command("git.log", "The commits."),
        _command("language.list"),
        _command("git.commit", "Commit the staged changes.", mutating=True),
    ]

    text = preamble(commands, "folder")

    assert "\n\n## git\nlog, commit*\n" in text and "\n\n## language\nlist" in text
    assert "`log` of git is git.log" in text
    assert "Those marked * may ask the user first" in text
    assert "The commits." not in text


def test_a_command_that_asks_for_some_arguments_only_is_marked_too():
    asking = CommandInfo("projects.send", "Sends.", False, {}, asks=lambda _arguments: False)

    assert "## projects\nsend*\n" in preamble([asking], "folder")


TOOL = re.compile(r"\b[a-z]+\.[a-z_]+\b")


@pytest.mark.parametrize("prefix, hint", HINTS.items())
def test_a_hint_appears_exactly_when_the_tools_it_names_are_there(prefix, hint):
    named = {tool for sentence in hint for tool in TOOL.findall(sentence)}

    whole = preamble([_command(name) for name in sorted(named | {f"{prefix}.example"})], "folder")
    bare = preamble([_command(f"{prefix}.example")], "folder")

    assert " ".join(hint) in whole
    assert f"## {prefix}" in bare
    for sentence in hint:
        assert (sentence in bare) is not bool(TOOL.search(sentence))


def test_without_an_fpga_project_only_the_waves_of_files_are_named():
    text = preamble([_command("fpga.waves"), _command("fpga.where"), _command("fpga.value_names")], "folder")
    assert text.endswith("## fpga\nwaves, where, value_names")


def test_a_session_is_told_of_the_tools_that_came_since():
    before, after = [_command("fpga.waves")], [_command("fpga.waves"), _command("fpga.simulate", mutating=True), _command("fpga.blocks")]
    known = {info.name for info in before}

    told = gained(after, known, "folder")

    assert "## fpga\nsimulate*, blocks\n" in told
    assert "fpga.simulate runs a test bench" in told and "fpga.soc" not in told
    assert gained(before, known, "folder") == ""


def test_the_worktree_sentence_appears_only_for_worktree():
    commands = [_command("git.status")]

    folder = preamble(commands, "folder")
    worktree = preamble(commands, "worktree")

    assert "own branch" not in folder.lower()
    assert "own branch" in worktree.lower()
    assert "merge" in worktree.lower()


@pytest.fixture
def full_project(tmp_path):
    """A trusted git repository from GitHub: every group of commands there is, but the manager's."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", "https://github.com/a/b.git"], check=True)
    (tmp_path / "meson.build").write_text("project('a')\n", encoding="utf-8")
    Trust().trust(tmp_path)
    core = open_workspace(tmp_path)
    register_window_commands(core)
    yield core
    core.close()


def test_the_preamble_of_a_whole_project_stays_short(full_project):
    commands = full_project.commands.list()

    groups = {info.name.split(".")[0] for info in commands}
    assert {"git", "github", "meson", "agents", "window", "review", "debug", "facts"} <= groups
    assert len(preamble(commands, "folder")) < 7800  # each session pays for it
    assert len(preamble(commands, "worktree")) < 7800


@pytest.mark.parametrize("files", [{}, {"meson.build": "project('a')\n"}, {"fpga.toml": 'top = "a"\n'}, {"Cargo.toml": '[package]\nname = "a"\n'}])
def test_the_preamble_of_a_project_names_only_tools_it_has(tmp_path, files):
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    Trust().trust(tmp_path)
    core = open_workspace(tmp_path)
    try:
        commands = core.commands.list()
        text = preamble(commands, "folder").replace(TOOLS, "")
    finally:
        core.close()

    assert set(TOOL.findall(text)) <= {info.name for info in commands}


def test_a_worktree_session_is_told_meson_results_come_back_in_the_answer():
    text = preamble([_command("meson.build")], "worktree")

    assert "Build panel" not in text
    assert "tool's answer" in text


def test_without_tools_the_preamble_lists_none_and_says_so():
    text = preamble([_command("git.status")], "worktree", tools=False)

    assert "git.status" not in text and "## git" not in text
    assert "unavailable" in text
    assert "own branch" in text


def test_an_agent_that_hides_the_tools_from_its_model_is_told_how_to_reach_them():
    how = {spec.name: spec.finds_tools for spec in load_agents()}
    commands = [_command("git.log")]

    told = preamble(commands, "folder", finds_tools=how["vibe"])

    assert "tools.mcp_candide.git_log" in told and "search_tool_functions" in told
    assert told.index("search_tool_functions") < told.index("## git")
    assert "search_tool_functions" not in preamble(commands, "folder", finds_tools=how["claude"])
    assert "search_tool_functions" not in preamble(commands, "folder", tools=False, finds_tools=how["vibe"])


def test_an_empty_folder_is_told_what_it_can_start_from():
    commands = [_command("project.templates"), _command("project.new")]
    assert "FPGA board" in preamble(commands, "folder", empty=True) and "FPGA board" not in preamble(commands, "folder")


def test_a_session_hears_of_new_tools_once():
    commands = Commands()
    commands.command("git.log")(lambda: None)
    news = Gained(commands, "folder")
    assert news() == ""
    commands.command("fpga.simulate")(lambda: None)
    assert "## fpga\nsimulate" in news()
    assert news() == ""


def test_that_candide_keeps_tools_is_said_before_the_groups():
    told = preamble([_command("git.log"), _command("project.tools")], "folder")
    assert told.index("before you download") < told.index("## git")
    assert "before you download" not in preamble([_command("git.log")], "folder")
