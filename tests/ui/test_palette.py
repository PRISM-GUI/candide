from candide.core.commands import Commands
from candide.ui.palette import IN_WORDS, command_query, label, matching, runnable, summary


def _commands():
    commands = Commands()

    @commands.command("a.plain")
    def plain():
        pass

    @commands.command("b.optional")
    def optional(limit: int = 3):
        return limit

    @commands.command("c.needs")
    def needs(sql: str):
        return sql

    return commands


def test_runnable_keeps_commands_that_need_no_argument():
    assert [info.name for info in runnable(_commands().list())] == [
        "a.plain",
        "b.optional",
    ]


def test_a_query_starting_with_the_prompt_asks_for_commands():
    assert command_query(">tests") == "tests"
    assert command_query("> run") == " run"
    assert command_query("src/a.py") is None


def test_the_label_shows_the_first_line_of_the_doc():
    commands = Commands()

    @commands.command("meson.tests")
    def tests():
        """Lists the test targets.

        More detail."""

    @commands.command("bare")
    def bare():
        pass

    by_name = {info.name: info for info in commands.list()}
    assert label(by_name["meson.tests"]) == "meson.tests — Lists the test targets."
    assert label(by_name["bare"]) == "bare"


def test_summary_says_what_a_command_returned():
    assert summary(None) == "done"
    assert summary([]) == "no results"
    assert summary([1]) == "1 result"
    assert summary([1, 2]) == "2 results"
    assert summary("pong") == "pong"
    assert summary("line one\nline two") == "line one"
    assert summary("x" * 200) == "x" * 159 + "…"


_ITEMS = [
    "File: Settings…  (Ctrl+,)", "View: Terminal  (Ctrl+`)", "Go: Commit of This Line", "Git: Commit…", "Edit: Toggle Comment  (Ctrl+/)",
    "debug.edit_breakpoint — Set the condition of a breakpoint, whatever the theme",
]  # fmt: skip


def test_an_item_is_found_by_what_other_programs_call_it():
    assert matching(_ITEMS, "dark theme") == ["File: Settings…  (Ctrl+,)"]
    assert matching(_ITEMS, "shell") == ["View: Terminal  (Ctrl+`)"]
    assert matching(_ITEMS, "blame") == ["Go: Commit of This Line"]


def test_what_a_command_says_of_itself_is_not_searched():
    assert matching(_ITEMS, "condition") == [] and matching(_ITEMS, "edit_br") == [_ITEMS[-1]]


def test_an_items_own_name_comes_before_another_word_for_it():
    assert matching(["View: Search", "File: Find in Files…"], "find") == ["File: Find in Files…", "View: Search"]


def test_a_command_for_the_user_shows_in_words():
    commands = Commands()

    @commands.command("window.update_syntax")
    def update():
        """Downloads the newest KDE syntax definitions."""

    assert label(commands.list()[0]) == IN_WORDS["window.update_syntax"]
