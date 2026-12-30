import time

from candide.ui.files import FileTree, menu_items


def _tree():
    tree = FileTree("/work", ["b.py", "src/a.py"])
    tree.set_letters({"b.py": "M", "src/a.py": "?"})
    return tree


def test_a_folder_offers_the_base_items_and_the_module_map():
    assert menu_items(is_file=False) == [
        "New file",
        "New folder",
        "Rename",
        "Move to\u2026",
        "Delete",
        "-",
        "Copy path",
        "Copy relative path",
        "Find in this folder\u2026",
        "Show in module map",
    ]


def test_a_file_without_a_git_letter_gets_no_diff_or_stage():
    assert menu_items(is_file=True) == [
        "New file",
        "New folder",
        "Rename",
        "Move to\u2026",
        "Delete",
        "-",
        "Copy path",
        "Copy relative path",
        "Compare with\u2026",
        "History of this file",
        "Attach to Agent Prompt",
    ]


def test_a_changed_file_gets_diff_and_stage():
    assert menu_items(is_file=True, letter="M") == [
        "New file",
        "New folder",
        "Rename",
        "Move to\u2026",
        "Delete",
        "-",
        "Copy path",
        "Copy relative path",
        "Compare with\u2026",
        "History of this file",
        "Attach to Agent Prompt",
        "-",
        "Open diff",
        "Stage",
    ]
    assert menu_items(is_file=True, letter="?")[-2:] == ["Open diff", "Stage"]


def test_letter_of_the_changed_files_and_nothing_else():
    tree = _tree()
    assert tree.letter_of(tree.id_of("b.py")) == "M"
    assert tree.letter_of(tree.id_of("src/a.py")) == "?"
    assert tree.letter_of(tree.root_at(0)) is None
    assert tree.letter_of(tree.id_of("src")) is None


def test_the_notes_tell_how_much_the_tests_ran():
    tree = FileTree("/p", ["b.py", "src/a.py", "src/c.py", "doc/x.md"])
    assert tree.set_coverage("src/a.py", (3, 0)) and tree.set_coverage("src/c.py", (0, 1)) and tree.set_coverage("b.py", (299, 1))
    tree.set_letters({"src/a.py": "M"})
    notes = {path: tree.note(tree.id_of(path)) for path in ("b.py", "src/a.py", "src", "doc", "doc/x.md")}
    assert notes == {"b.py": "99 %", "src/a.py": "M  100 %", "src": "\u2022  75 %", "doc": "", "doc/x.md": ""}
    assert tree.note(tree.root_at(0)) == "99 %"


def test_coverage_follows_the_last_run_and_the_files():
    tree = FileTree("/p", ["src/a.py", "src/c.py"])
    tree.set_coverage("src/a.py", (1, 1))
    tree.set_coverage("src/c.py", (2, 0))
    assert not tree.set_coverage("src/a.py", (1, 1))  # nothing new to show
    assert tree.note(tree.id_of("src")) == "75 %"
    tree.set_files(["src/a.py"])
    assert tree.note(tree.id_of("src")) == "50 %"
    assert tree.set_coverage("src/a.py", None)
    assert tree.note(tree.id_of("src")) == ""


def test_a_folder_with_no_file_is_shown_before_the_files(tmp_path):
    tree = FileTree(tmp_path, ["a.py", "src/b.py"], ["src", "empty", "empty/deep"])
    assert [tree.label(tree.child_at(0, i)) for i in range(tree.child_count(0))] == ["empty", "src", "a.py"]
    empty = tree.id_of("empty")
    assert not tree.is_file(empty) and tree.has_children(empty)
    deep = tree.id_of("empty/deep")
    assert not tree.is_file(deep) and not tree.has_children(deep)
    assert tree.parent(deep) == empty and tree.parent(empty) == 0
    assert set(tree.folders()) == {"src", "empty", "empty/deep"}
    tree.set_files(["a.py"], [])
    assert tree.parent(empty) is None and tree.folders() == []


def test_a_file_that_comes_in_a_large_project_costs_little():
    """It took 1.5 s with 30,000: each had its row made again."""
    names = [f"src/m{d % 20}/d{d}/f{f}.py" for d in range(300) for f in range(100)]
    tree = FileTree("/work", names)
    started = time.process_time()
    tree.set_files([*names, "src/m1/new.py"])
    folder = tree.id_of("src/m1")
    assert [tree.label(tree.child_at(folder, i)) for i in range(tree.child_count(folder))][-2:] == ["d81", "new.py"]
    assert time.process_time() - started < 0.4
