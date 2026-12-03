import pathlib

from candide.plugins.meson_wraps import Wrap
from candide.ui.git_view import Row
from candide.ui.wraps_view import wrap_rows


def _wrap(name, kind="wrap-file", version="1.0-1", downloaded=True, wrapdb=True):
    return Wrap(name, kind, version, name, wrapdb, downloaded, pathlib.Path(f"subprojects/{name}.wrap"))


def test_each_wrap_shows_its_version_and_what_is_wrong_with_it():
    wraps = [_wrap("fmt"), _wrap("sdl3", downloaded=False), _wrap("ycpp", "wrap-git", "abc123", wrapdb=False)]
    rows = wrap_rows(wraps, {"fmt": "outdated", "sdl3": "up to date"}, {}, {"ycpp": ["meson.build"]})
    assert rows == [
        Row("fmt 1.0-1 · outdated", ("wrap", "fmt")),
        Row("sdl3 1.0-1 · not downloaded", ("wrap", "sdl3")),
        Row("ycpp abc123 (git) · patch files differ", ("wrap", "ycpp")),
    ]


def test_a_wrap_without_version_shows_its_kind():
    assert wrap_rows([_wrap("local", "wrap-redirect", "", wrapdb=False)], {}, {}, {}) == [
        Row("local (redirect)", ("wrap", "local"))
    ]


def test_keys_an_update_dropped_are_listed_to_restore():
    lost = {"sdl3": {"wrap-file": {"diff_files": "a.patch"}, "provide": {"sdl3": "sdl3_dep"}}}
    rows = wrap_rows([_wrap("sdl3")], {}, lost, {})
    assert rows[-2:] == [
        Row("Lost on update (1)", None),
        Row("  sdl3: diff_files, sdl3", ("lost", "sdl3")),
    ]


def test_no_wraps():
    assert wrap_rows([], {}, {}, {}) == [Row("No wraps", None)]
