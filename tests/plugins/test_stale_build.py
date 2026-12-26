import os

from candide.plugins.stale_build import changed_since


def test_only_the_project_s_newer_files_are_told(tmp_path):
    root = tmp_path / "p"
    (root / "sub").mkdir(parents=True)
    made = root / "build.ninja"
    for path, when in ((made, 100), (root / "old", 50), (root / "sub/new", 200), (tmp_path / "outside", 200)):
        path.touch()
        os.utime(path, (when, when))
    files = ["old", str(root / "sub/new"), "sub/new", "../outside", str(tmp_path / "outside"), str(root / "../outside"), "gone", "a\0b", ""]
    assert changed_since(root, files, made) == ["sub/new"]
    assert changed_since(root, files, root / "no.ninja") == [] == changed_since(root, files, None)
