import pytest

from candide.core.code_model import FileChange, TextEdit
from candide.core.location import Position, Range
from candide.core.project_changes import described, refusal

_START = Range(Position(0, 0), Position(0, 0))


def _edit(path):
    return TextEdit(path, _START, "x")


def test_a_change_in_its_order_is_not_refused(tmp_path):
    (tmp_path / "a.c").write_text("")
    changes = [
        FileChange("create", "new/b.c"), _edit("new/b.c"), FileChange("rename", "a.c", "c.c"), _edit("c.c"),
        FileChange("delete", "new/b.c"), FileChange("create", "new/b.c"),
    ]
    assert refusal(tmp_path, changes, set()) == ""


def test_what_is_refused_and_why(tmp_path):
    (tmp_path / "a.c").write_text("")
    (tmp_path / "folder").mkdir()
    (tmp_path / "out").symlink_to(tmp_path.parent)
    for change, why in (
        (FileChange("create", "../b.c"), "it would change ../b.c, which is not the project's"),
        (FileChange("rename", "a.c", str(tmp_path.parent / "b.c")), f"it would change {tmp_path.parent / 'b.c'}, which is not the project's"),
        (FileChange("create", "out/b.c"), "it would change out/b.c, which is not the project's"),
        (FileChange("create", ".git/hooks/pre-commit"), "it would change .git/hooks/pre-commit, which is not the project's"),
        (_edit(".git/config"), "it would change .git/config, which is not the project's"),
        (FileChange("create", "a.c"), "a.c already exists"),
        (FileChange("rename", "b.c", "c.c"), "b.c is not there"),
        (FileChange("rename", "a.c", "folder"), "folder already exists"),
        (FileChange("delete", "b.c"), "b.c is not there"),
        (FileChange("delete", "folder"), "it would delete the folder folder"),
        (FileChange("delete", "a.c"), "a.c has unsaved edits"),
        (_edit("b.c"), "b.c is not there"),
        (FileChange("create", "a.c", lenient=True), ""),
        (FileChange("delete", "b.c", lenient=True), ""),
    ):
        assert refusal(tmp_path, [change], {"a.c"}) == why


@pytest.mark.parametrize("folder", [".GIT", ".Git", ".git.", ".git ", "GIT~1", ".git::$INDEX_ALLOCATION", ".Candide", "sub/.GIT"])
def test_gits_folder_under_any_name_a_disk_knows_it_by(tmp_path, folder):
    assert refusal(tmp_path, [FileChange("create", f"{folder}/hooks/x")], set()) == f"it would change {folder}/hooks/x, which is not the project's"
    assert refusal(tmp_path, [FileChange("create", ".github/x")], set()) == ""


@pytest.mark.parametrize("mark", ["\u200c", "\u200f", "\u202a", "\u202e", "\u206a", "\u206f", "\ufeff"])
def test_an_invisible_character_a_mac_passes_over_is_refused(tmp_path, mark):
    for path in (f".g{mark}it/hooks/x", f"src/a{mark}.c"):
        assert refusal(tmp_path, [FileChange("create", path)], set()).endswith("which is not the project's")


def test_the_folder_git_keeps_its_files_in_whatever_its_name(tmp_path):
    (tmp_path / "store/hooks").mkdir(parents=True)
    (tmp_path / ".git").symlink_to("store")
    assert refusal(tmp_path, [FileChange("create", "store/hooks/x")], set()) == "it would change store/hooks/x, which is not the project's"
    assert refusal(tmp_path, [FileChange("rename", "store", "s")], set()) == "it would change store, which is not the project's"
    assert refusal(tmp_path, [FileChange("create", "src/x")], set()) == ""


def test_a_git_folder_of_any_name_and_a_link_to_none(tmp_path):
    for name in ("objects", "refs", "hooks"):
        (tmp_path / "sub/store" / name).mkdir(parents=True)
    (tmp_path / "sub/store/HEAD").write_text("ref: refs/heads/main\n")
    assert refusal(tmp_path, [FileChange("create", "sub/store/hooks/x")], set()) == "it would change sub/store/hooks/x, which is not the project's"
    assert refusal(tmp_path, [FileChange("rename", "sub", "lib")], set()) == ""  # nothing in it changes
    (tmp_path / ".git").symlink_to("gone")
    assert refusal(tmp_path, [FileChange("create", "gone/x")], set()) == "it would change gone/x, which is not the project's"


def test_what_is_shown_of_it():
    changes = [_edit("a.c"), FileChange("create", "n.c"), _edit("n.c"), FileChange("rename", "b.c", "c.c"), FileChange("delete", "d.c")]
    assert described([*changes, _edit("a.c")]) == "Create n.c\nRename b.c to c.c\nDelete d.c\nEdit a.c"
    assert described([_edit(f"{n}.c") for n in range(15)]).split("\n")[-2:] == ["Edit 11.c", "... and 3 more"]
