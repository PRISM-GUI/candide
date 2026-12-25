from candide.ui.file_icons import FOLDER, icon_for
from candide.ui.files import FileTree


def test_the_tree_shows_folders_and_typed_files():
    tree = FileTree("/w", ["src/app.py", "meson.build", "notes.xyz"])

    assert tree.icon(tree.root_at(0)) == FOLDER
    assert tree.icon(tree.id_of("src")) == FOLDER
    assert tree.icon(tree.id_of("src/app.py")) == icon_for("x.py")
    assert tree.icon(tree.id_of("meson.build")) == icon_for("meson.build") != icon_for("x.py")
    assert tree.icon(tree.id_of("notes.xyz")) == icon_for("x")


def test_changed_files_show_their_git_letter_and_folders_holding_them_a_dot(tmp_path):
    from candide.ui.files import FileTree

    tree = FileTree(tmp_path, ["src/a.py", "src/b.py", "README.md"])
    tree.set_letters({"src/a.py": "M", "new.txt": "?"})
    marks = {path: (tree.note(node), tree.tone(node)) for path in ("src/a.py", "src/b.py", "src", "README.md") for node in [tree.id_of(path)]}
    assert marks["src/a.py"] == ("M", "modified")
    assert marks["src/b.py"] == ("", None)
    assert marks["src"] == ("•", "modified")
    assert marks["README.md"] == ("", None)
    assert tree.label(tree.id_of("src/a.py")) == "a.py"  # what Rename starts from
    tree.set_letters({})
    assert tree.note(tree.id_of("src/a.py")) == ""
