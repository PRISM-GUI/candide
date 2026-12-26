import time

import pytest

from candide.core.markdown_tables import aligned


def test_the_columns_come_one_under_the_other():
    text = "Before | not\n\nname|speed | é\n---|--:|:-:\nsolar wind|400|日本\n| a \\| b | 1\nAfter\n"
    assert aligned(text) == (
        "Before | not\n\n| name       | speed | é    |\n| ---------- | ----: | :--: |\n| solar wind |   400 | 日本 |\n| a \\| b     |     1 |      |\nAfter\n"
    )
    assert aligned(aligned(text)) == aligned(text)


@pytest.mark.parametrize(
    "text",
    [
        "", "a | b", "a | b\nc | d", "a\n---\n", "```\na|b\n-|-\n```", "    a|b\n    -|-", "a|b\n-|-\n1|2|3",  # three cells under two heads
        "a|b\n-|-\n" + "x" * 300 + "|2", "~~~~\n~~~\na|b\n-|-\n~~~~",
    ],
)
def test_what_is_no_table_or_cannot_be_drawn_stays(text):
    assert aligned(text) == text


def test_a_long_page_takes_no_time():
    begun = time.process_time()
    aligned("a|b\n-|-\n1|2\n\n" * 20_000 + "|" * 100_000 + "\n" + " |" * 50_000)
    assert time.process_time() - begun < 3
