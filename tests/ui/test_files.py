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
        "Delete",
        "-",
        "Copy path",
        "Copy relative path",
        "Show in module map",
    ]


def test_a_file_without_a_git_letter_gets_no_diff_or_stage():
    assert menu_items(is_file=True) == [
        "New file",
        "New folder",
        "Rename",
        "Delete",
        "-",
        "Copy path",
        "Copy relative path",
    ]


def test_a_changed_file_gets_diff_and_stage():
    assert menu_items(is_file=True, letter="M") == [
        "New file",
        "New folder",
        "Rename",
        "Delete",
        "-",
        "Copy path",
        "Copy relative path",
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
