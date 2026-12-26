import os

import pytest

from candide.core import manual_pages
from candide.core.manual_pages import NoManualPage, manual_page


@pytest.fixture
def man(tmp_path, monkeypatch):
    if os.name == "nt":
        pytest.skip("a shell script")
    tool = tmp_path / "man"
    tool.write_text('#!/bin/sh\n[ "$3" = printf ] || { echo "No manual entry for $3" >&2; exit 16; }\nprintf "\\nN\\bNA\\bA\\n   %s %s %s %s\\n\\n" "$1" "$2" "$3" "$MANWIDTH"\n')
    tool.chmod(0o755)
    monkeypatch.setattr(manual_pages.programs, "find", lambda _name, outside=(): str(tool))
    return tmp_path


def test_the_librarys_page_is_asked_before_the_commands(man):
    assert manual_page("printf", man) == "NA\n   -S 2:3:3p:3type:7:5:1 printf 100"


def test_what_there_is_no_page_of_is_said(man, monkeypatch):
    with pytest.raises(NoManualPage, match="No manual page for my_function"):
        manual_page("my_function", man)
    for wrong in ("", "-k", "../notes", "a b", "x;y", "printf\n"):
        with pytest.raises(NoManualPage, match="not the name"):
            manual_page(wrong, man)
    monkeypatch.setattr(manual_pages.programs, "find", lambda _name, outside=(): None)
    with pytest.raises(NoManualPage, match="man is not installed"):
        manual_page("printf", man)
