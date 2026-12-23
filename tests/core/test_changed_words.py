from candide.core.changed_words import changed_words


def test_the_words_that_changed_in_a_line():
    old, new = changed_words(["out = 1.5 * em;"], ["out = 2.5 * em * k;"])
    assert old == [(0, 6, 7)]
    assert new == [(0, 6, 7), (0, 14, 18)]


def test_offsets_are_bytes():
    assert changed_words(["é = a + b"], ["é = c + b"]) == ([(0, 5, 6)], [(0, 5, 6)])


def test_a_whole_new_line_is_not_marked_its_colour_says_it():
    kept = ["first line here", "second line here"]
    old, new = changed_words(kept, [kept[0], "a new one", kept[1]])
    assert old == [] and new == []


def test_a_line_new_but_for_its_last_sign_is_not_marked():
    old = ["case ordered: out.indent = 1.5f * em * width(b.level + 1); out.marker = b.info; break;"]
    new = [
        "case ordered:",
        "    out.indent = items(b.level + 1);",
        "    out.marker = b.info;",
        "    if (b.loose) below = 0.4f * em;",
        "    return;",
    ]
    assert [line for line, *_ in changed_words(old, new)[1]] == [1]


def test_lines_with_little_in_common_have_no_marks():
    assert changed_words(["import os"], ["x = [1, 2, 3]"]) == ([], [])
    assert changed_words([], ["new"]) == changed_words(["old"], []) == ([], [])


def test_too_much_to_compare_has_no_marks():
    lines = [f"a{n} b{n}" for n in range(2000)]
    assert changed_words(lines, lines[1:]) == ([], [])


def test_only_the_indentation_changed():
    assert changed_words(["  call(a, b)"], ["      call(a, b)"]) == ([], [])
