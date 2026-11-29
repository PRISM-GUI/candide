import pydantic
import pytest

from candide.core.commands import Commands


def test_a_registered_command_runs_with_validated_arguments():
    commands = Commands()

    @commands.command("demo.add")
    def add(a: int, b: int = 1) -> int:
        """Adds."""
        return a + b

    assert commands.run("demo.add", a="2") == 3


def test_bad_arguments_raise_a_validation_error():
    commands = Commands()

    @commands.command("demo.add")
    def add(a: int, b: int = 1) -> int:
        """Adds."""
        return a + b

    with pytest.raises(pydantic.ValidationError):
        commands.run("demo.add", a="x")


def test_a_misspelled_argument_is_refused():
    commands = Commands()

    @commands.command("demo.add")
    def add(a: int, b: int = 1) -> int:
        """Adds."""
        return a + b

    with pytest.raises(pydantic.ValidationError):
        commands.run("demo.add", a=2, typo=5)


def test_list_gives_name_doc_mutating_and_schema():
    commands = Commands()

    @commands.command("demo.add", mutating=True)
    def add(a: int, b: int = 1) -> int:
        """Adds."""
        return a + b

    [info] = commands.list()

    assert (info.name, info.doc, info.mutating) == ("demo.add", "Adds.", True)
    assert info.schema["properties"]["a"]["type"] == "integer"
    assert "b" in info.schema["properties"]


def test_unknown_command_raises_key_error():
    commands = Commands()

    with pytest.raises(KeyError):
        commands.run("no.such.command")


def test_a_name_registered_twice_is_refused():
    commands = Commands()

    @commands.command("demo.add")
    def add(a: int) -> int:
        return a

    with pytest.raises(ValueError):

        @commands.command("demo.add")
        def again(a: int) -> int:
            return a
