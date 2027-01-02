"""What the repository says of each file."""

import subprocess

import pytest

from conftest import remove

from candide.core.core import open_workspace
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.trust import Trust
from candide.core.workspace import is_vendored, vendored_part
from candide.plugins.git_facts import parse_churn, parse_notes

AT = Range(Position(0, 0), Position(0, 0))


def _git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _commit(root, name, text, author="Ada"):
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text)
    _git(root, "add", "-A")
    _git(root, "-c", f"user.name={author}", "-c", "user.email=a@example.com", "commit", "-m", f"change {name}")


@pytest.fixture
def core(tmp_path):
    Trust().trust(tmp_path)
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "config", "grep.column", "true")  # the user's own settings change what git prints
    _git(tmp_path, "config", "color.grep", "always")
    (tmp_path / ".gitignore").write_text("build/\n")
    _commit(tmp_path, "a.py", "x = 1\n# TODO: say why\n")
    _commit(tmp_path, "a.py", "x = 2\n# TODO: say why\n", "Bob")
    _commit(tmp_path, "vendor/lib.c", "// FIXME theirs\n")
    _commit(tmp_path, "a.py", "x = 3\n# TODO: say why\n")
    _commit(tmp_path, "b.py", "y = 1  # HACK\nTODOS = 2\n")
    core = open_workspace(tmp_path)
    yield core
    core.close()


def _problem(core, path):
    core.facts.replace("lsp", path, [Fact("diagnostic", Location(path, AT), "lsp", None, "bad", data={"severity": "error"})])


def test_a_file_keeps_what_it_was_called_before_and_its_authors():
    raw = (
        "\x01Ada\0002026-12-24\0\n3\t1\tnew.py\0-\t-\tlogo.png\0\x01Bob\0002026-12-23\0\n1\t1\t\0old.py\0new.py\0"
        "\x01Bob\0002026-12-22\0\x01Bob\0002026-12-21\0\n10\t0\told.py\0"
    )
    churn = parse_churn(raw)
    assert set(churn) == {"new.py", "logo.png"}
    new = churn["new.py"]
    assert (new.commits, new.added, new.removed, new.last) == (3, 14, 2, "2026-12-24")
    assert new.authors.most_common() == [("Bob", 2), ("Ada", 1)] and churn["logo.png"].added == 0


def test_a_note_says_its_word_and_its_line():
    (note,) = parse_notes("src/a.c\00012\0    // FIXME before the TODO\nnode_modules/x.js\0001\0// TODO\n")
    assert (note.path, note.line, note.word, note.text) == ("src/a.c", 11, "FIXME", "// FIXME before the TODO")


def test_vendored_goes_by_the_folder():
    assert is_vendored("subprojects/fmt/a.cc") and is_vendored("x/Third_Party/a.h")
    assert not is_vendored("src/vendor.py")
    assert vendored_part("subprojects/fmt/src/a.cc") == "fmt" and vendored_part("x/Third_Party/zlib/a.h") == "zlib"
    assert vendored_part("subprojects/fmt.wrap") == vendored_part("src/a.cc") == ""


def test_hot_spots_are_files_changed_often_that_have_problems(core):
    assert core.commands.run("facts.hot_spots") == []
    _problem(core, "a.py")
    _problem(core, "b.py")
    spots = core.commands.run("facts.hot_spots")
    assert [(s["path"], s["score"], s["commits"], s["authors"], s["notes"]) for s in spots] == [("a.py", 3, 3, 2, 1), ("b.py", 1, 1, 1, 1)]
    churn = core.facts.query("select * from file_churn where path = 'a.py'")
    assert churn[0]["mostly"] == "Ada" and churn[0]["added"] == 4 and churn[0]["last"]
    assert core.facts.query("select path from file_churn where path like 'vendor%'") == []


def test_a_new_commit_is_read_again(core):
    core.fact_readers["churn"]()
    _commit(core.workspace.root, "b.py", "y = 2\n")
    core.fact_readers["churn"]()
    assert core.facts.query("select commits from file_churn where path = 'b.py'") == [{"commits": 2}]


def test_the_notes_are_listed_and_their_number_kept_when_it_changes(core):
    root = core.workspace.root
    (root / "build").mkdir()
    (root / "build" / "made.py").write_text("# TODO ignored\n")
    (root / "new.py").write_text("# FIXME not in git yet\n")
    said = core.commands.run("facts.notes")
    assert said["total"] == 3
    assert [(n["path"], n["line"], n["word"]) for n in said["notes"]] == [("a.py", 2, "TODO"), ("b.py", 1, "HACK"), ("new.py", 1, "FIXME")]
    assert core.commands.run("facts.notes", word="hack")["total"] == 1
    assert core.commands.run("facts.notes", path="a.py", limit=1)["notes"][0]["text"] == "# TODO: say why"
    remove(root / "new.py")
    core.commands.run("facts.notes")
    counts = core.facts.query("select sum(value) as n from fact_history where kind = 'note_count' group by run order by run")
    assert [row["n"] for row in counts] == [3, 2]


def test_without_trust_nothing_is_read(tmp_path):
    _git(tmp_path, "init")
    core = open_workspace(tmp_path)
    try:
        assert not core.fact_readers.keys() & {"churn", "notes"}
        assert "facts.notes" not in {info.name for info in core.commands.list()}
    finally:
        core.close()
