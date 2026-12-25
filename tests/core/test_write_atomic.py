import os

import pytest

from candide.core.breakpoints import is_valid
from candide.core.line_marks import write_saved
from candide.core import files
from candide.core.settings import user_only
from candide.core.files import write_atomic


def _planted(tmp_path, name):
    victim = tmp_path / "outside" / "victim.txt"
    victim.parent.mkdir()
    victim.write_text("precious", encoding="utf-8")
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / (name + ".tmp")).symlink_to(victim)
    return victim, folder / name


def test_a_planted_temporary_symlink_does_not_redirect_the_write(tmp_path):
    victim, target = _planted(tmp_path, "data.json")

    write_atomic(target, "new")

    assert victim.read_text(encoding="utf-8") == "precious"
    assert target.read_text(encoding="utf-8") == "new"


def test_a_planted_temporary_symlink_does_not_redirect_the_breakpoints_save(tmp_path):
    victim, target = _planted(tmp_path, "breakpoints.json")

    write_saved(target, {"a.py": [{"line": 1}]})

    assert victim.read_text(encoding="utf-8") == "precious"
    assert "a.py" in target.read_text(encoding="utf-8")


def test_a_planted_temporary_symlink_does_not_redirect_the_settings(tmp_path, monkeypatch):
    victim, target = _planted(tmp_path, "settings.toml")
    monkeypatch.setenv("CANDIDE_CONFIG_DIR", str(target.parent))

    target.write_text("", encoding="utf-8")
    user_only().set_entry("servers", "python", "ty")

    assert victim.read_text(encoding="utf-8") == "precious"
    assert '"python" = "ty"' in target.read_text(encoding="utf-8")


def test_a_failed_replace_leaves_the_old_file_and_no_temporary(tmp_path, monkeypatch):
    target = tmp_path / "data.json"
    target.write_text("old", encoding="utf-8")
    monkeypatch.setattr(os, "replace", lambda *_: (_ for _ in ()).throw(OSError("no")))

    with pytest.raises(OSError):
        write_atomic(target, "new")

    assert target.read_text(encoding="utf-8") == "old"
    assert [each.name for each in tmp_path.iterdir()] == ["data.json"]


def test_a_symlinked_breakpoints_file_is_neither_read_nor_written(tmp_path):
    from candide.core.line_marks import read_saved

    (tmp_path / "a.py").write_text("x\n", encoding="utf-8")
    victim = tmp_path / "victim.json"
    victim.write_text('{"a.py": [{"line": 0}]}', encoding="utf-8")
    link = tmp_path / "breakpoints.json"
    link.symlink_to(victim)

    assert read_saved(link, tmp_path, is_valid) == {}
    with pytest.raises(OSError):
        write_saved(link, {"a.py": [{"line": 5}]})
    assert victim.read_text(encoding="utf-8") == '{"a.py": [{"line": 0}]}'


def test_a_candide_folder_resolving_outside_the_workspace_is_not_used(tmp_path):
    from candide.core.core import _persist_dir

    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "project"
    root.mkdir()
    (root / ".candide").symlink_to(outside)

    assert _persist_dir(root) is None


def test_a_file_read_just_now_is_replaced_a_little_later(tmp_path, monkeypatch):
    target, refused, replace = tmp_path / "data.json", [], os.replace

    def busy(old, new):
        if len(refused) < 3:
            refused.append(new)
            raise PermissionError("another process reads it")
        replace(old, new)

    monkeypatch.setattr(files, "_READ_SECONDS", 5.0)
    monkeypatch.setattr(os, "replace", busy)
    write_atomic(target, "new")
    assert target.read_text() == "new" and len(refused) == 3
    monkeypatch.setattr(files, "_READ_SECONDS", 0.05)
    monkeypatch.setattr(os, "replace", lambda *_: (_ for _ in ()).throw(PermissionError("for good")))
    with pytest.raises(PermissionError):
        write_atomic(target, "newer")
    assert target.read_text() == "new" and [each.name for each in tmp_path.iterdir()] == ["data.json"]
