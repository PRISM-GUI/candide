import pytest

pytest.importorskip("prism")

from candide.ui.editor_keys import undone_apart


class _Document:
    """Of the editor's own edits, only its undo groups count here."""

    def __init__(self):
        self.groups = 0

    def break_undo_group(self):
        self.groups += 1


def test_an_edit_that_fails_still_ends_its_undo_group():
    document = _Document()
    with pytest.raises(ValueError):
        with undone_apart(document):
            raise ValueError("the edit failed")
    assert document.groups == 2
