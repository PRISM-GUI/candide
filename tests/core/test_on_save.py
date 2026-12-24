import pytest

from candide.core.edits import apply_edits
from candide.core.on_save import tidied

TRIM, FINAL = {"trim_trailing_whitespace": "true"}, {"insert_final_newline": "true"}


@pytest.mark.parametrize(
    "said, text, saved",
    [
        ({}, "a  \nb", "a  \nb"),
        (TRIM, "a  \n\t\n𝒳é \t\nb", "a\n\n𝒳é\nb"),
        (FINAL, "a  \nb", "a  \nb\n"),
        (FINAL, "a\n", "a\n"),
        (FINAL, "", ""),
        (TRIM | FINAL, "a\nb  ", "a\nb\n"),
        (TRIM | FINAL, "a\n  ", "a\n"),
        ({"trim_trailing_whitespace": "false"}, "a ", "a "),
    ],
)
def test_what_a_save_tidies(said, text, saved):
    assert apply_edits(text, tidied("a.py", text, said)) == saved
