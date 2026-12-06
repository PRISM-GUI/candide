import pytest

from candide.core.code_model import Unavailable
from candide.lsp.class_bases import class_bases


def test_names_attributes_and_subscripts_give_their_last_name():
    text = "class A(Base, mod.Other, Generic[T]):\n    pass\n"

    assert class_bases(text, 0) == [
        ("Base", 0, 8),
        ("Other", 0, 18),
        ("Generic", 0, 25),
    ]


def test_a_multi_line_statement_gives_each_base_on_its_own_line():
    text = "class A(\n    Base,\n    Other,\n):\n    pass\n"

    assert class_bases(text, 0) == [("Base", 1, 4), ("Other", 2, 4)]


def test_characters_are_utf16_units_not_bytes():
    assert class_bases("class \U0001d400(B):\n    pass\n", 0) == [("B", 0, 9)]


def test_keywords_are_not_bases():
    assert class_bases("class A(B, metaclass=M):\n    pass\n", 0) == [("B", 0, 8)]


def test_a_class_without_bases_or_a_line_without_a_class_gives_none():
    assert class_bases("class A:\n    x = 1\n", 0) == []
    assert class_bases("class A:\n    x = 1\n", 1) == []


@pytest.mark.parametrize(
    "text, line, reason",
    [
        ("class A(B:\n    pass\n", 0, "parse"),
        ("class A(\n    B,\n    C,\n    D):\n    pass\n", 2, "first line"),
        ("class A(make()):\n    pass\n", 0, "base"),
    ],
)
def test_what_cannot_be_read_is_unavailable(text, line, reason):
    with pytest.raises(Unavailable, match=reason):
        class_bases(text, line)
