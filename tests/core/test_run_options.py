import pytest

from candide.core import run_options
from candide.core.run_options import KeptRunOptions, OptionsError, RunOptions, of_target, words


def test_arguments_are_separated_as_a_shell_does_and_nothing_more(monkeypatch):
    monkeypatch.setattr(run_options.os, "name", "posix")  # what a shell does; Windows' own splitting has its own test
    assert words("""--n 3 "two words" 'it"s' a\\ b""") == ["--n", "3", "two words", 'it"s', "a b"]
    assert words("*.txt $HOME ~ #1 a|b") == ["*.txt", "$HOME", "~", "#1", "a|b"]
    assert words("  ") == [] and words('""') == [""]
    with pytest.raises(OptionsError, match="quote is not closed"):
        words('--name "ada')


def test_on_windows_a_backslash_is_a_part_of_a_path(monkeypatch):
    monkeypatch.setattr(run_options.os, "name", "nt")
    assert words(r'C:\data\new "C:\two words\x"') == [r"C:\data\new", r"C:\two words\x"]


def test_variables_have_a_name_and_a_value():
    assert RunOptions(variables='A=1 B="x y" C= D=a=b').environment() == {"A": "1", "B": "x y", "C": "", "D": "a=b"}
    for wrong in ("A", "=1", "A=1 B"):
        with pytest.raises(OptionsError, match="NAME=value"):
            RunOptions(variables=wrong).environment()


def test_the_folder_is_the_programs_own_unless_one_is_said(tmp_path):
    (tmp_path / "data").mkdir()
    own = tmp_path / "build"
    own.mkdir()
    assert RunOptions().cwd(tmp_path, own) == own
    assert RunOptions(folder=" data ").cwd(tmp_path, own) == tmp_path / "data"
    assert RunOptions(folder=str(own)).cwd(tmp_path, tmp_path) == own
    with pytest.raises(OptionsError, match="no folder missing"):
        RunOptions(folder="missing").cwd(tmp_path, own)


def test_they_are_kept_for_each_program_and_follow_a_file(tmp_path):
    file = tmp_path / "run.json"
    kept = KeptRunOptions(file)
    kept.keep("a.py", RunOptions("--n 3", terminal=True))
    kept.keep(of_target("app"), RunOptions(folder="data"))
    kept.move("a.py", "b.py")
    again = KeptRunOptions(file)
    assert again.of("b.py") == RunOptions("--n 3", terminal=True) and again.of("a.py") == RunOptions()
    assert again.of(of_target("app")).folder == "data"
    again.keep("b.py", RunOptions())  # nothing to keep
    assert KeptRunOptions(file).of("b.py") == RunOptions() and KeptRunOptions(file).before("b.py") == (RunOptions("--n 3", terminal=True),)


def test_a_program_moved_to_its_own_name_keeps_its_options():
    kept = KeptRunOptions()
    kept.keep("a.py", RunOptions("--n 3"))
    kept.move("a.py", "a.py")
    assert kept.of("a.py") == RunOptions("--n 3")


def test_what_a_program_ran_with_earlier_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(run_options, "_EARLIER", 2)
    kept = KeptRunOptions(tmp_path / "run.json")
    for arguments in ("1", "2", "1", "3", "", "4"):
        kept.keep("a.py", RunOptions(arguments))
    again = KeptRunOptions(tmp_path / "run.json")
    assert again.of("a.py") == RunOptions("4") and again.before("a.py") == (RunOptions("3"), RunOptions("1"))
    kept.keep("b.py", RunOptions())
    assert kept.programs() == ["a.py"]


def test_the_shown_file_and_the_project_have_a_name(tmp_path):
    root = tmp_path / "two words"
    (root / "data").mkdir(parents=True)
    options = RunOptions("--in {file} --json {} x{project}/y", "FILE={file} ROOT={project}", "{project}/data")
    wanted = options.wanted(root, root, "src/a.py")
    shown = str(root / "src/a.py")  # `{file}`, as this system writes a path
    assert wanted.words == ["--in", shown, "--json", "{}", f"x{root}/y"]
    assert wanted.environment == {"FILE": shown, "ROOT": str(root)} and wanted.folder == root / "data"
    with pytest.raises(OptionsError, match="{file} stands for the shown one"):
        options.wanted(root, root, None)
    assert RunOptions("a").wanted(root, root, None).words == ["a"]


def test_a_file_that_says_something_else_is_passed_over(tmp_path):
    file = tmp_path / "run.json"
    for text in ("[1]", "{", '{"a.py": 3}'):
        file.write_text(text)
        assert KeptRunOptions(file).programs() == []
    file.write_text('{"a.py": {"arguments": 3, "folder": "x", "more": 1}}')
    assert KeptRunOptions(file).of("a.py") == RunOptions(folder="x")


def test_only_the_last_ones_are_kept(monkeypatch):
    monkeypatch.setattr(run_options, "_MOST", 2)
    kept = KeptRunOptions()
    for name in "abc":
        kept.keep(name, RunOptions(name))
    assert kept.programs() == ["b", "c"]
