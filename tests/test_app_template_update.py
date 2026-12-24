import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.project_update import Updated
from candide.core.trust import Trust


@pytest.mark.parametrize("made", [True, False])
def test_the_file_menu_updates_a_project_made_from_a_template(tmp_path, monkeypatch, made):
    if made:
        (tmp_path / ".copier-answers.yml").write_text("_src_path: gh:x/y\n_commit: v1\n")
    Trust().trust(tmp_path)
    monkeypatch.setattr(
        "candide.plugins.project_setup.project_update.update", lambda root, trusts: Updated("gh:x/y", "v1", "v2", ("a",), ())
    )
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=20) as app:
            assert ("Update from Template" in window.file_menu.items) == made
            if made:
                window._post(lambda: window._menu_chosen("Update from Template"))
                app.wait_until(lambda: window.status.value == "Update from Template: now at v2, 1 file changed", 10)
    finally:
        window.close()
