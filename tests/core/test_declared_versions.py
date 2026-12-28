"""The version controls a small file describes: the ones of ours, the user's own in their place, and what is read of a
program's output."""

import pytest

from candide.core.declared_versions import (
    Commit,
    changes_in,
    declared_versions,
    filled,
    history_in,
    paths_to_commit,
    unusable_files,
    version_control_of,
)
from candide.core.extensions import files_of


@pytest.fixture
def own(tmp_path, monkeypatch):
    """A folder of the user's own files, as the settings one."""
    monkeypatch.setenv("CANDIDE_CONFIG_DIR", str(tmp_path))

    def write(text, name="mine"):
        (tmp_path / "versions").mkdir(exist_ok=True)
        (tmp_path / "versions" / f"{name}.toml").write_text(text, encoding="utf-8")

    return write


def test_our_files_describe_mercurial_and_subversion():
    found = declared_versions()
    assert sorted(found) == ["mercurial", "subversion"]
    assert unusable_files() == []
    mercurial = found["mercurial"]
    assert (mercurial.title, mercurial.folder, mercurial.program) == ("Mercurial", ".hg", "hg")
    assert mercurial.environment == {"HGPLAIN": "+strictflags"}
    assert mercurial.changes.command == ["status", "-0", "."] and mercurial.changes.separator == "\0"
    assert mercurial.changes.letters == {"R": "D"}
    assert mercurial.history is not None and "{count}" in mercurial.history.command
    assert mercurial.commands.text == ["cat", "-r", ".", "--", "relpath:{path}"]
    assert found["subversion"].history is None
    assert found["subversion"].changes.letters == {"C": "U"}  # a conflict, which is no letter of a commit


def test_a_file_of_the_user_takes_the_place_of_ours(own):
    text = files_of("versions")["mercurial"].read_text(encoding="utf-8")
    own(text.replace('title = "Mercurial"', 'title = "Mercurial, mine"'), "mercurial")
    found = declared_versions()
    assert found["mercurial"].title == "Mercurial, mine"
    assert sorted(found) == ["mercurial", "subversion"]


@pytest.mark.parametrize(
    "text, why",
    [
        ("title = [", ""),
        ('title = "x"\nfolder = ".x"\nprogram = "x"\n[changes]\ncommand = ["status"]\npattern = "(?P<path>.+)"\n[commands]\ntext = ["cat"]\n', "letter"),
        ('title = "x"\nfolder = ".x"\nprogram = "x"\n[changes]\ncommand = ["status"]\npattern = "(?P<letter>.) (?P<path>.+)"\n[commands]\ntext = ["cat"]\nno = 1\n', "no"),
        ('title = "x"\nfolder = ".x"\n[changes]\ncommand = ["status"]\npattern = "(?P<letter>.) (?P<path>.+)"\n[commands]\ntext = ["cat"]\n', "program"),
        ('title = "x"\nfolder = ".x"\nprogram = "x"\n[changes]\ncommand = []\npattern = "(?P<letter>.) (?P<path>.+)"\n[commands]\ntext = ["cat"]\n', "changes.command"),
    ],
)
def test_a_file_that_cannot_be_used_says_why_in_a_line_and_the_others_stay(own, text, why):
    own(text)
    ((file, said),) = unusable_files()
    assert file == "versions/mine.toml"
    assert why in said and "\n" not in said
    assert "subversion" in declared_versions()


def test_the_changes_are_read_with_candide_letters():
    mercurial = declared_versions()["mercurial"]
    text = "M a.py\0! gone.py\0R renamed.py\0? new.py\0"
    assert changes_in(mercurial.changes, text) == [
        ("a.py", "M"),
        ("gone.py", "!"),  # deleted without telling the control: no letter of a commit, its own
        ("renamed.py", "D"),
        ("new.py", "?"),
    ]


def test_a_commit_takes_the_files_the_control_knows():
    changes = [("a.py", "M"), ("added.py", "A"), ("old.py", "D"), ("gone.py", "!"), ("new.py", "?"), ("both.py", "U")]
    assert paths_to_commit(changes) == ["a.py", "added.py", "old.py"]


def test_a_path_that_is_not_inside_the_project_is_left_out():
    mercurial = declared_versions()["mercurial"]
    assert changes_in(mercurial.changes, "M ../up.py\0M /etc/hosts\0M sub/a.py\0") == [("sub/a.py", "M")]


def test_the_history_is_read_line_by_line():
    mercurial = declared_versions()["mercurial"]
    text = "abc123\tAna\t2024-01-01 12:00 +0000\tfirst change\nwhat hg said\n"
    assert history_in(mercurial.history, text) == [Commit("abc123", "Ana", "2024-01-01 12:00 +0000", "first change")]


def test_a_command_is_filled_and_each_path_is_a_word_of_its_own():
    mercurial = declared_versions()["mercurial"]
    assert filled(mercurial.commands.commit, message="two words", paths=["a b.py", "c.py"]) == [
        "commit",
        "--message=two words",
        "--",
        "relpath:a b.py",
        "relpath:c.py",
    ]
    assert filled(["log", "-l", "{count}"], count=5) == ["log", "-l", "5"]
    assert filled(mercurial.history.command, count=50)[-1] == r"{node|short}\t{author|person}\t{date|isodate}\t{desc|firstline}\n"
    assert filled(["{unknown}", "{path}"], path="a.py") == ["{unknown}", "a.py"]
    assert filled(["{path}"], path="--config=x") == ["./--config=x"]  # a file, for a program whose words have no "--"
    assert filled(["{paths}@"], paths=["-a", "b"]) == ["./-a@", "b@"]


def test_the_project_s_own_folder_is_enough(tmp_path):
    assert version_control_of([".hg/hgrc", "a.py"], tmp_path).title == "Mercurial"


def test_the_working_copy_above_the_project_counts_too(tmp_path):
    (tmp_path / ".hg").mkdir()
    project = tmp_path / "sub" / "proj"
    project.mkdir(parents=True)
    assert version_control_of(["a.py"], project).title == "Mercurial"


@pytest.mark.parametrize("files", [[".git/HEAD"], [".git/HEAD", ".hg/hgrc"]])
def test_git_as_near_or_nearer_leaves_it_to_git(tmp_path, files):
    (tmp_path / ".hg").mkdir()
    assert version_control_of(files, tmp_path) is None


def test_nothing_of_the_kind_is_no_version_control(tmp_path):
    assert version_control_of(["a.py"], tmp_path) is None
