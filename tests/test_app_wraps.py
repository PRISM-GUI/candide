"""The Meson panel's Wraps tab: the project's wraps, their status, a guarded update, restore,
redownload (asked first) and adding one from WrapDB; a fake meson stands in for the real one."""

import json

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from conftest import write_fake_meson

_ZLIB = "[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.0\ndiff_files = zlib.patch\n"
_STATUS = "Subproject status\n zlib not up to date. Have 1.0, but 1.3.1 is available.\n"


@pytest.fixture
def project(tmp_path, monkeypatch):
    fake = write_fake_meson(tmp_path, monkeypatch)
    root = tmp_path / "proj"
    (root / "subprojects").mkdir(parents=True)
    (root / "meson.build").write_text("project('x')\n")
    (root / "subprojects" / "zlib.wrap").write_text(_ZLIB)
    fake.after.mkdir()
    (fake.after / "zlib.wrap").write_text("[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.3.1\n")
    fake.outputs.write_text(json.dumps({"wrap status": {"out": _STATUS}, "wrap search": {"out": "fmt\nfmtlog"}}))
    window = build_window(open_workspace(root))
    yield window, root, fake
    window.close()


def _labels(window):
    return [row.label for row in window.wraps_rows.rows()]


def _calls(fake):
    return [json.loads(line) for line in fake.log.read_text().splitlines()] if fake.log.exists() else []


def test_the_wraps_tab_lists_the_wraps_and_marks_the_outdated(project):
    window, _root, _fake = project
    with prism.headless(window, timeout=10) as app:
        app.wait_until(lambda: _labels(window) == ["zlib 1.0 · not downloaded"], 5)
        window.wraps_status.value += 1
        app.wait_until(lambda: _labels(window) == ["zlib 1.0 · outdated · not downloaded"], 5)


def test_an_update_that_drops_a_key_says_so_and_restore_puts_it_back(project):
    window, root, _fake = project
    with prism.headless(window, timeout=10) as app:
        app.wait_until(lambda: _labels(window)[:1] == ["zlib 1.0 · not downloaded"], 5)
        window.wraps_rows.selected = 0
        window.wraps_update.value += 1
        app.wait_until(lambda: "  zlib: diff_files" in _labels(window), 5)
        assert "Restore" in window.status.value
        window.wraps_rows.selected = _labels(window).index("  zlib: diff_files")
        window.wraps_restore.value += 1
        app.wait_until(lambda: "Lost on update (1)" not in _labels(window), 5)
    text = (root / "subprojects" / "zlib.wrap").read_text()
    assert "diff_files = zlib.patch" in text
    assert "wrapdb_version = 1.3.1" in text


def test_a_wrap_row_opens_its_file(project):
    window, _root, _fake = project
    with prism.headless(window, timeout=10) as app:
        app.wait_until(lambda: bool(_labels(window)), 5)
        window._post(lambda: window.wraps_rows_source.activate(0))
        app.wait_until(lambda: window.current_path == "subprojects/zlib.wrap", 5)


def test_redownload_asks_first(project):
    window, _root, fake = project
    with prism.headless(window, timeout=10) as app:
        app.wait_until(lambda: bool(_labels(window)), 5)
        window.wraps_rows.selected = 0
        window.wraps_redownload.value += 1
        app.wait_until(lambda: window.wraps_confirm.open, 5)
        assert not any(call[:2] == ["subprojects", "purge"] for call in _calls(fake))
        window.wraps_yes.value += 1
        app.wait_until(lambda: ["subprojects", "download", "zlib"] in _calls(fake), 5)
        assert ["subprojects", "purge", "--confirm", "zlib"] in _calls(fake)


def test_add_searches_wrapdb_and_installs_the_chosen_one(project):
    window, _root, fake = project
    with prism.headless(window, timeout=10) as app:
        app.wait_until(lambda: bool(_labels(window)), 5)
        window.wraps_query.value = "fmt"
        window.wraps_add.value += 1
        app.wait_until(lambda: window.quick_open.open, 5)
        window._post(lambda: window._quick.open_row(0))
        app.wait_until(lambda: ["wrap", "install", "fmt"] in _calls(fake), 5)


def test_copy_patch_files_copies_those_of_the_selected_wrap(project):
    window, _root, fake = project
    with prism.headless(window, timeout=10) as app:
        app.wait_until(lambda: bool(_labels(window)), 5)
        window.wraps_rows.selected = 0
        window.wraps_copy.value += 1
        app.wait_until(lambda: ["subprojects", "packagefiles", "--apply", "--", "zlib"] in _calls(fake), 5)


def test_patch_files_that_are_not_there_are_offered_before_meson_fails(project):
    window, root, fake = project
    (root / "subprojects/packagefiles/zlib").mkdir(parents=True)
    (root / "subprojects/packagefiles/zlib/meson.build").write_text("project('zlib')\n")
    (root / "subprojects/zlib.wrap").write_text("[wrap-file]\ndirectory = zlib\npatch_directory = zlib\n")
    with prism.headless(window, timeout=20) as app:
        (root / "subprojects/zlib").mkdir()  # downloaded while Candide is open
        app.wait_until(lambda: "zlib has not the patch files" in window.of_text.value and "meson.build" in window.of_text.value and window.of_there.value, 10)
        window.of_yes.value += 1
        app.wait_until(lambda: ["subprojects", "packagefiles", "--apply", "--", "zlib"] in _calls(fake), 5)
        (root / "subprojects/zlib/meson.build").write_text("project('zlib')\n")
        app.wait_until(lambda: not window.of_there.value and _labels(window) == ["zlib"], 10)
        (root / "subprojects/packagefiles/zlib/meson.build").write_text("project('zlib', version: '2')\n")
        app.wait_until(lambda: window.of_there.value and _labels(window) == ["zlib \u00b7 patch files differ"], 10)
        (root / "subprojects/zlib.wrap").unlink()
        app.wait_until(lambda: "meson.patch_files.zlib" not in window._offers._waiting, 10)


def test_a_wrap_of_a_subproject_source_has_its_patch_files_checked_there(tmp_path, monkeypatch):
    write_fake_meson(tmp_path, monkeypatch)
    root, source = tmp_path / "proj", tmp_path / "proj" / "sub"
    (source / "subprojects" / "packagefiles" / "zlib").mkdir(parents=True)
    (source / "meson.build").write_text("project('sub')\n")
    (source / "subprojects" / "zlib.wrap").write_text(
        "[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.3.1\npatch_directory = zlib\n"
    )
    (source / "subprojects" / "packagefiles" / "zlib" / "a.patch").write_text("a\n")
    (source / "subprojects" / "zlib").mkdir()  # downloaded, without its copy of the patch file
    window = build_window(open_workspace(root))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: _labels(window) == ["zlib 1.3.1 · patch files differ"], 5)
    finally:
        window.close()
