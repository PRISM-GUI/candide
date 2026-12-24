import os
import pathlib
import sys

import pytest

from candide.core import server_choice, tools
from candide.core.languages import Formatter, Language, Languages, Server
from candide.core.settings import user_only


def _python():
    return Languages.load_builtin().get("python")


def _saved_file() -> pathlib.Path:
    return pathlib.Path(os.environ["CANDIDE_CONFIG_DIR"]) / "settings.toml"


def _choose(language, server):
    user_only().set_entry("servers", language.name, server)


def _format_with(language, formatter):
    user_only().set_entry("formatters", language.name, formatter)


def test_the_first_server_is_the_default_without_a_file():
    assert server_choice.chosen(_python()).name == "basedpyright"


def test_a_saved_choice_is_read_back():
    _choose(_python(), "ty")

    assert server_choice.chosen(_python()).name == "ty"


def test_an_unknown_server_name_in_the_file_means_the_default():
    _choose(_python(), "gone")

    assert server_choice.chosen(_python()).name == "basedpyright"


def test_an_unknown_server_has_no_name():
    with pytest.raises(ValueError):
        server_choice.named(_python(), "nope")


def test_a_failed_replace_keeps_the_old_choice(monkeypatch):
    _choose(_python(), "ty")

    def fail(source, target):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        _choose(_python(), "pylsp")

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
    _choose(cpp, "b")
    _choose(_python(), "ty")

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


def test_the_first_formatter_found_is_the_default():
    there, ghost = Formatter("there", [sys.executable]), Formatter("ghost", ["no-such-formatter"])
    plain = Language("plain", ["*.p"], "", formatters=[ghost, there])

    assert server_choice.formatter(plain) == there
    _format_with(plain, "ghost")
    assert server_choice.formatter(plain) == ghost  # the user's word, there or not
    _format_with(plain, "nothing")
    assert server_choice.formatter(plain) is server_choice.NO_FORMATTER


def test_a_language_that_lists_no_formatter_has_its_server():
    assert server_choice.formatter(Language("plain", ["*.p"], "")).name == "language server"
