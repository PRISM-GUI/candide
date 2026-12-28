"""A diff is coloured the same way whatever else colours the files."""

import prism

from candide.ui.file_looks import highlight_of
from candide.core.core import open_workspace
from candide.ui.git_view import DIFF_LANGUAGE


def test_a_patch_file_reads_as_the_diffs_of_the_git_pane(tmp_path, monkeypatch):
    """KDE's definition, once downloaded, shows removed lines in green and added ones plain."""
    monkeypatch.setattr(prism, "has_syntax", True)
    monkeypatch.setattr(prism, "syntax_for", lambda _name: "Diff")
    core = open_workspace(tmp_path)
    try:
        assert highlight_of(core, "fix.patch") == highlight_of(core, "sub/fix.DIFF") == DIFF_LANGUAGE
    finally:
        core.close()
