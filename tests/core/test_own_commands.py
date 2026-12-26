import json
import shutil
import subprocess

import pytest

from candide.core.own_commands import kept_commands, OwnCommand, OwnCommandError


def test_commands_are_kept_in_their_order_and_one_keeps_its_place_under_a_new_name(tmp_path):
    kept = kept_commands(tmp_path / "commands.json")
    kept.keep("docs", OwnCommand("make html", "doc"))
    kept.keep("serve", OwnCommand("npm start", terminal=True))
    kept.keep("manual", OwnCommand("make html", "doc"), instead_of="docs")
    kept.keep("late", OwnCommand("true"), instead_of="forgotten")
    again = kept_commands(tmp_path / "commands.json")
    assert list(again.all().items()) == [
        ("manual", OwnCommand("make html", "doc")), ("serve", OwnCommand("npm start", terminal=True)), ("late", OwnCommand("true"))
    ]
    again.forget("serve")
    assert list(kept_commands(tmp_path / "commands.json").all()) == ["manual", "late"]


def test_what_another_wrote_there_is_read_with_care(tmp_path):
    entries = {"a": {"line": "ls", "folder": 3, "terminal": "yes"}, "b": {"line": 4}, "c": "ls", "d": {"line": "ls\nrm x"}, "": {"line": "ls"}}
    (tmp_path / "commands.json").write_text(json.dumps(entries))
    assert kept_commands(tmp_path / "commands.json").all() == {"a": OwnCommand("ls")}
    (tmp_path / "commands.json").write_text("[")
    assert kept_commands(tmp_path / "commands.json").all() == {}


@pytest.mark.skipif(shutil.which("sh") is None, reason="no sh here")
@pytest.mark.parametrize("line", ["printf %s {file}", 'printf %s "{file}"', "printf %s '{file}'"])
def test_the_shown_file_is_one_word_whatever_its_name(tmp_path, line):
    root = tmp_path / "it's $HOME"
    root.mkdir()
    argv = OwnCommand(line).argv(shutil.which("sh"), root, "a b.py")
    assert subprocess.run(argv, capture_output=True, text=True).stdout == f"{root}/a b.py"


def test_without_a_shown_file_it_says_so(tmp_path):
    with pytest.raises(OwnCommandError, match="Open a file: {file} stands for the shown one"):
        OwnCommand("cat {file}").argv("", tmp_path, None)


def test_a_folder_that_is_not_there(tmp_path):
    assert OwnCommand("ls").cwd(tmp_path) == tmp_path
    with pytest.raises(OwnCommandError, match="There is no folder doc"):
        OwnCommand("ls", "doc").cwd(tmp_path)
