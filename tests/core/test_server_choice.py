import os
import pathlib
import sys

import pytest

from candide.core import server_choice, tools
from candide.core.languages import Language, Languages, Server


def _python():
    return Languages.load_builtin().get("python")


def _saved_file() -> pathlib.Path:
    return pathlib.Path(os.environ["CANDIDE_CONFIG_DIR"]) / "languages.toml"


def test_the_first_server_is_the_default_without_a_file():
    assert server_choice.chosen(_python()).name == "basedpyright"


def test_a_saved_choice_is_read_back():
    server_choice.choose(_python(), "ty")

    assert server_choice.chosen(_python()).name == "ty"


def test_an_unknown_server_name_in_the_file_means_the_default():
    _saved_file().write_text('python = "gone"\n', encoding="utf-8")

    assert server_choice.chosen(_python()).name == "basedpyright"


def test_choosing_an_unknown_server_is_refused():
    with pytest.raises(ValueError):
        server_choice.choose(_python(), "nope")


def test_a_failed_replace_keeps_the_old_choice(monkeypatch):
    server_choice.choose(_python(), "ty")

    def fail(source, target):
        raise OSError("disk full")

    monkeypatch.setattr(server_choice.os, "replace", fail)
    with pytest.raises(OSError):
        server_choice.choose(_python(), "pylsp")

    assert server_choice.chosen(_python()).name == "ty"
    assert not list(_saved_file().parent.glob("*.tmp"))


def test_a_server_without_an_executable_is_not_installed():
    assert server_choice.installed(Server("ghost", ["no-such-server-xyz"])) is False


def test_the_command_is_resolved_next_to_the_interpreter_when_not_on_the_path():
    command = server_choice.command(Server("my-server", ["my-server", "--flag"]))

    assert command[0].endswith("my-server")
    assert command[1:] == ["--flag"]


def test_a_name_that_is_not_a_bare_toml_key_keeps_the_other_choices():
    cpp = Language(
        "c++",
        ["*.cc"],
        "",
        servers=[Server("a", [sys.executable]), Server("b", [sys.executable])],
    )
    server_choice.choose(cpp, "b")
    server_choice.choose(_python(), "ty")

    assert server_choice.chosen(cpp).name == "b"
    assert server_choice.chosen(_python()).name == "ty"


def test_choices_mark_the_current_server_and_the_missing_ones():
    ruby = Language(
        "ruby",
        ["*.rb"],
        "",
        servers=[
            Server("present", [sys.executable]),
            Server("ghost", ["no-such-server-xyz"]),
        ],
    )

    assert server_choice.choices(ruby) == [
        ("present (current)", "present"),
        ("ghost (not installed)", "ghost"),
    ]


def test_a_server_in_the_tools_environment_is_found_before_the_path(tmp_path, monkeypatch):
    own = tools.executable("fake-server")
    own.parent.mkdir(parents=True)
    own.touch()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "fake-server").touch()
    monkeypatch.setenv("PATH", str(elsewhere))

    assert server_choice.command(Server("fake-server", ["fake-server"]))[0] == str(own)


def test_a_missing_server_with_an_install_recipe_offers_the_install():
    ruby = Language(
        "ruby",
        ["*.rb"],
        "",
        servers=[
            Server("present", [sys.executable]),
            Server("ghost", ["no-such-server-xyz"], install="ghost"),
        ],
    )

    assert server_choice.choices(ruby) == [
        ("present (current)", "present"),
        ("ghost (not installed: install)", "ghost"),
    ]
