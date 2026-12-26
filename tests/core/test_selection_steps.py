import time

from candide.core.selection_steps import wider

CODE = 'import os\n\ndef f(a):\n    x = g("some words", [a])\n\n    return x\n\ny = 1\n'


def _grown(text, at):
    """All that a caret at the first `|` of `text` grows to."""
    start = end = at
    found = []
    while (span := wider(text, start, end)) is not None:
        start, end = span
        found.append(text[start:end])
    return found


def test_it_grows_by_word_quotes_brackets_line_block_and_all():
    assert _grown(CODE, CODE.index("words") + 2) == [
        "words",
        "some words",
        '"some words"',
        '"some words", [a]',
        '("some words", [a])',
        'x = g("some words", [a])',
        '    x = g("some words", [a])',
        '    x = g("some words", [a])\n\n    return x',
        'def f(a):\n    x = g("some words", [a])\n\n    return x',
        CODE.rstrip("\n"),
        CODE,
    ]


def test_each_step_holds_the_one_before():
    for at in range(len(CODE) + 1):
        start, end = at, at
        while (span := wider(CODE, start, end)) is not None:
            assert span[0] <= start and end <= span[1] and span != (start, end)
            start, end = span
        assert (start, end) == (0, len(CODE))


def test_a_bracket_in_a_text_closes_none_of_the_code():
    text = 'f(a, ")", b)'
    assert _grown(text, text.index("b"))[:2] == ["b", 'a, ")", b']


def test_brackets_in_a_text_are_seen_from_inside():
    text = "s = 'a (b c) d'"
    assert _grown(text, text.index("c"))[:4] == ["c", "b c", "(b c)", "a (b c) d"]


def test_a_paragraph_of_a_text():
    text = "one two.\nThree.\n\nFour.\n"
    assert "one two.\nThree." in _grown(text, 2)


def test_nothing_is_larger_than_all():
    assert wider("", 0, 0) is None and wider("abc", 0, 3) is None
    assert _grown("\n\n", 1) == ["\n\n"]


def test_a_large_file_answers_at_once():
    text = "    f(a, [b, {c}])\n" * 60_000
    begun = time.process_time()
    wider(text, len(text) // 2, len(text) // 2)
    assert time.process_time() - begun < 3.0  # 0.1 s alone
