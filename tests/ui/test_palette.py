from candide.core.commands import Commands
from candide.ui.palette import command_query, label, runnable, summary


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
    assert summary("x" * 200) == "x" * 79 + "…"
