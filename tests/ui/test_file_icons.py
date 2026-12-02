from candide.ui.file_icons import FILE, FOLDER, icon_for
from candide.ui.files import FileTree

PYTHON = ""
C = ""
CPP = ""
GIT = ""
MESON = ""


def test_a_file_gets_the_icon_of_its_type():
    assert icon_for("app.py") == PYTHON
    assert icon_for("stubs.pyi") == PYTHON
    assert icon_for("main.c") == C
    assert icon_for("widget.cpp") == CPP


def test_the_extension_is_matched_whatever_its_case():
    assert icon_for("MAIN.C") == C
    assert icon_for("Setup.PY") == PYTHON


def test_some_files_are_known_by_their_whole_name():
    assert icon_for("meson.build") == MESON
    assert icon_for("meson_options.txt") == MESON
    assert icon_for(".gitignore") == GIT
    assert icon_for("LICENSE") == icon_for("COPYING")


def test_anything_else_is_a_plain_file():
    assert icon_for("notes.xyz") == FILE
    assert icon_for("Makefile.unknown") == FILE
    assert icon_for("noextension") == FILE


def test_the_tree_shows_folders_and_typed_files():
    tree = FileTree("/w", ["src/app.py", "meson.build", "notes.xyz"])

    assert tree.icon(tree.root_at(0)) == FOLDER
    assert tree.icon(tree.id_of("src")) == FOLDER
    assert tree.icon(tree.id_of("src/app.py")) == PYTHON
    assert tree.icon(tree.id_of("meson.build")) == MESON
    assert tree.icon(tree.id_of("notes.xyz")) == FILE
