import json
import os
import shutil
import subprocess

import pytest

from candide.core.own_commands import kept_commands, OwnCommand, OwnCommandError


def test_commands_are_kept_in_their_order_and_one_keeps_its_place_under_a_new_name(tmp_path):
    kept = kept_commands(tmp_path / "commands.kept")
    kept.keep("docs", OwnCommand("make html", "doc"))
    kept.keep("serve", OwnCommand("npm start", terminal=True))
    kept.keep("manual", OwnCommand("make html", "doc"), instead_of="docs")
    kept.keep("late", OwnCommand("true"), instead_of="forgotten")
    again = kept_commands(tmp_path / "commands.kept")
    assert list(again.all().items()) == [
        ("manual", OwnCommand("make html", "doc")), ("serve", OwnCommand("npm start", terminal=True)), ("late", OwnCommand("true"))
    ]
    again.forget("serve")
    assert list(kept_commands(tmp_path / "commands.kept").all()) == ["manual", "late"]


def test_what_another_wrote_there_is_read_with_care(tmp_path):
    entries = {"a": {"line": "ls", "folder": 3, "terminal": "yes"}, "b": {"line": 4}, "c": "ls", "d": {"line": "ls\nrm x"}, "": {"line": "ls"}}
    (tmp_path / "commands.kept").write_text(json.dumps(entries))
    assert kept_commands(tmp_path / "commands.kept").all() == {"a": OwnCommand("ls")}
    (tmp_path / "commands.kept").write_text("[")
    assert kept_commands(tmp_path / "commands.kept").all() == {}


_ODD = "a b $(touch hacked) `touch hacked` \" ' $HOME;touch hacked.py"


def _said(shell, line, root, shown=_ODD):
    command = OwnCommand(line)
    env = {**os.environ, **command.variables(root, shown)}
    return subprocess.run(command.argv(shell, root), capture_output=True, text=True, cwd=root, env=env).stdout


@pytest.mark.skipif(os.name == "nt", reason="paths are written otherwise")
@pytest.mark.parametrize("shell", ["sh", "bash", "zsh", "fish"])
@pytest.mark.parametrize(
    "line, said",
    [
        ("printf '<%s>' {file} end", "<{}><end>"),
        ("printf '<%s>' \"{file}\" end", "<{}><end>"),
        ("printf '<%s>' '{file}' end", "<{}><end>"),
        ("printf '<%s>' \"out/{file}s it's\" end", "<out/{}s it's><end>"),
        ("printf '<%s>' 'say \"{file}\"' end", "<say \"{}\"><end>"),
        ("printf '<%s>' \"$(printf %s {file})\" end", "<{}><end>"),
        ("printf '<%s>' \"\\$({file})\" end", "<$({})><end>"),
        ("printf '<%s>' \"\\$(\" {file}", "<$(><{}>"),
        ("printf '<%s>' \"$( (printf %s) ; printf %s {file})\"", "<{}>"),
        ("printf '<%s>' \"$(printf %s \"{file}\")\" \\\"{file}", "<{0}><\"{0}>"),
    ],
)
def test_the_shown_file_is_one_word_and_never_code_whatever_its_name(tmp_path, shell, line, said):
    if (program := shutil.which(shell)) is None:
        pytest.skip(f"no {shell} here")
    assert _said(program, line, tmp_path) == said.format(os.path.join(tmp_path, _ODD))
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(os.name == "nt", reason="the stand-ins are scripts")
def test_powershell_and_nu_have_their_own_ways(tmp_path):
    for shell in ("pwsh", "nu"):
        (tmp_path / shell).write_text("#!/bin/sh\n")
        (tmp_path / shell).chmod(0o755)
    root = tmp_path / "project"
    line = lambda shell, text: OwnCommand(text).argv(str(tmp_path / shell), root)[-1]
    assert line("pwsh", 'cat {file} "`"{project}/x"') == 'cat "${env:CANDIDE_FILE}" "`"${env:CANDIDE_PROJECT}/x"'
    assert line("nu", "open {file}") == "open $env.CANDIDE_FILE"
    for shell, text in (("pwsh", "cat '{file}'"), ("nu", 'open "{file}"')):
        with pytest.raises(OwnCommandError, match="does not read {file} within these quotes"):
            line(shell, text)


def test_backquotes_are_refused_their_quotes_are_too_odd_to_follow(tmp_path):
    shell = shutil.which("sh")  # one a backquote runs a program in: Windows' own shell reads it as an escape
    if shell is None:
        pytest.skip("no sh here")
    with pytest.raises(OwnCommandError, match="instead of"):
        OwnCommand("echo `cat {file}`").argv(shell, tmp_path)
    assert OwnCommand("cat {file}; echo `date`").argv(shell, tmp_path)[-1].endswith("`date`")


def test_without_a_shown_file_it_says_so(tmp_path):
    with pytest.raises(OwnCommandError, match="Open a file: {file} stands for the shown one"):
        OwnCommand("cat {file}").variables(tmp_path, None)
    assert OwnCommand("ls {project}").variables(tmp_path, None) == {"CANDIDE_PROJECT": str(tmp_path)}


def test_a_folder_that_is_not_there(tmp_path):
    assert OwnCommand("ls").cwd(tmp_path) == tmp_path
    with pytest.raises(OwnCommandError, match="There is no folder doc"):
        OwnCommand("ls", "doc").cwd(tmp_path)
