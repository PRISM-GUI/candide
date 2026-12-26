from candide.ui.context_menus import editor_items, output_items, selected_text, selected_words, tab_items

CLOSE = ["Close saved", "Close all", "Reopen closed tab", "-", "Move to the other side"]


def test_a_document_tab_offers_close_saved_and_the_path_items():
    assert tab_items("src/app.py", ["src/app.py"]) == [
        *CLOSE,
        "-",
        "Copy path",
        "Copy relative path",
        "Show in Files",
    ]


def test_a_panel_tab_offers_no_app_items():
    assert tab_items("problems", ["src/app.py"]) == []


def test_a_diff_tab_offers_no_path_items():
    """A diff tab's name is not a path: copying it or showing it in Files would be wrong."""
    assert tab_items("diff:staged:src/app.py", ["diff:staged:src/app.py"]) == CLOSE
    assert tab_items("diagram:d.mmd", ["diagram:d.mmd"]) == CLOSE
    assert tab_items("review:3:a.txt", ["review:3:a.txt"]) == [*CLOSE, "Discard edits"]


def test_an_output_panel_offers_only_the_items_that_work_there():
    assert output_items(copy_selection=True, clear=True) == ["Copy", "Copy all", "Clear"]
    assert output_items(copy_selection=True, clear=False) == ["Copy", "Copy all"]
    assert output_items(copy_selection=False, clear=True) == ["Copy all", "Clear"]


def test_the_editor_offers_its_navigation_and_edit_commands():
    assert editor_items() == [
        "Go to Definition",
        "Show Definition Here",
        "Go to Implementation",
        "Find References",
        "Rename Symbol…",
        "Quick Fix…",
        "-",
        "Show in symbol graph",
        "Module map",
        "History of this file",
        "History of these lines",
        "-",
        "Format Document",
        "Format Selection",
        "-",
        "Cut",
        "Copy",
        "Paste",
        "Compare With Clipboard",
    ]


def test_a_selection_within_one_line_is_that_slice():
    assert selected_text("abc\ndef", ((1, 1), (1, 3))) == "ef"


def test_a_selection_over_lines_takes_the_tail_the_middle_and_the_head():
    assert selected_text("one\ntwo\nthree\nfour", ((0, 1), (2, 2))) == "ne\ntwo\nth"


def test_an_empty_selection_copies_nothing():
    assert selected_text("abc", ((0, 1), (0, 1))) == ""


def test_selection_offsets_count_utf8_bytes():
    assert selected_text("é=1", ((0, 0), (0, 2))) == "é"


def test_editor_items_offer_show_diagram_in_markdown():
    assert "Show diagram" in editor_items(markdown=True)
    assert "Show diagram" not in editor_items()
    items = editor_items(markdown=True)
    assert items[items.index("History of these lines") + 1] == "Show diagram"


def test_the_editor_offers_agents_where_there_are_some():
    items = editor_items(agents=True)
    assert items[items.index("Format Selection") + 1] == "Ask an agent\u2026" and "Ask an agent\u2026" not in editor_items()


def test_what_changed_since_a_kept_version_offers_it_back():
    assert tab_items("diff:x", ["diff:x"], kept=True) == ["Take this version back", "-", *CLOSE]


def test_what_the_status_bar_says_of_a_selection():
    lines = ["one", "é a", "three"]
    assert selected_words(lines, ((1, 0), (1, 0))) == ""
    assert selected_words(lines, ((1, 3), (1, 0))) == "2 selected"  # letters, not bytes
    assert selected_words(lines, ((0, 0), (2, 0))) == "2 lines, 8 characters"
    assert selected_words(["x" * 1200], ((0, 0), (0, 1200))) == "1,200 selected"


def test_the_memory_of_a_value_is_offered_only_where_it_can_be_read():
    assert editor_items(paused=True, memory=True)[:4] == ["Show Value as Table", "Show Memory", "Stop When It Changes", "-"]
    assert editor_items(paused=True)[:2] == ["Show Value as Table", "-"] and "Show Memory" not in editor_items(memory=True)
