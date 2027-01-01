import hashlib

import pytest

from candide.plugins.meson_wraps import (
    Wrap,
    fails_in,
    lost_keys,
    made_of_another_wrap,
    parse_wrap_status,
    read_wraps,
    restore_keys,
    stale_copies,
    with_the_patch_files,
)


def _write(tmp_path, relative, text):
    path = tmp_path / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_read_wraps_lists_and_sorts(tmp_path):
    _write(
        tmp_path,
        "subprojects/b.wrap",
        "[wrap-git]\ndirectory = b\nurl = https://x/b\nrevision = v2\n",
    )
    _write(
        tmp_path,
        "subprojects/a.wrap",
        "[wrap-file]\ndirectory = a\nsource_hash = h\nwrapdb_version = 1.0\n",
    )
    (tmp_path / "subprojects" / "a").mkdir()  # a is downloaded, b is not

    wraps = read_wraps(tmp_path)

    assert [wrap.name for wrap in wraps] == ["a", "b"]
    assert wraps[0] == Wrap(
        "a", "wrap-file", "1.0", "a", True, True, tmp_path / "subprojects" / "a.wrap"
    )
    assert wraps[1] == Wrap(
        "b", "wrap-git", "v2", "b", False, False, tmp_path / "subprojects" / "b.wrap"
    )


def test_read_wraps_without_wrapdb_version_and_without_a_directory(tmp_path):
    _write(
        tmp_path,
        "subprojects/plain.wrap",
        "[wrap-file]\nsource_url = https://x/y.tar.gz\nsource_hash = h\n",
    )

    wraps = read_wraps(tmp_path)

    assert wraps == [
        Wrap(
            "plain",
            "wrap-file",
            "",
            "plain",
            False,
            False,
            tmp_path / "subprojects" / "plain.wrap",
        )
    ]


def test_read_wraps_of_a_broken_file_is_unknown(tmp_path):
    _write(tmp_path, "subprojects/broken.wrap", "[wrap-file\ndirectory = broken\n")

    wraps = read_wraps(tmp_path)

    assert wraps == [
        Wrap(
            "broken",
            "unknown",
            "",
            "broken",
            False,
            False,
            tmp_path / "subprojects" / "broken.wrap",
        )
    ]


def test_read_wraps_of_a_non_wrap_section_is_unknown(tmp_path):
    _write(tmp_path, "subprojects/odd.wrap", "[something-else]\ndirectory = odd\n")

    wraps = read_wraps(tmp_path)

    assert wraps[0].kind == "unknown"
    assert wraps[0].directory == "odd"


def test_read_wraps_without_subprojects_is_empty(tmp_path):
    assert read_wraps(tmp_path) == []


# The lines, exactly as the installed meson's wraptool.status prints them
# (`print('', name, ...)` puts a leading space; two kinds go to stderr).
_STATUS_TEXT = (
    "Subproject status\n"
    " zlib up to date. Branch main, revision 1234.\n"
    " curl not up to date. Have main abc, but main def is available.\n"
    " missing not available in wrapdb.\n"
    " local Wrap file not from wrapdb.\n"
)


def test_parse_wrap_status_of_every_kind_the_code_prints():
    assert parse_wrap_status(_STATUS_TEXT) == {
        "zlib": "up to date",
        "curl": "outdated",
        "missing": "unknown",
        "local": "unknown",
    }


def test_parse_wrap_status_ignores_the_header_and_blank_lines():
    assert parse_wrap_status("Subproject status\n\n") == {}


def test_lost_keys_of_a_dropped_key():
    before = (
        "[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.0\ndiff_files = a.diff\n"
    )
    after = "[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.3.1\n"

    assert lost_keys(before, after) == {"wrap-file": {"diff_files": "a.diff"}}


def test_lost_keys_of_a_whole_section_dropped():
    before = "[wrap-file]\ndirectory = zlib\n\n[extra]\nmine = 1\n"
    after = "[wrap-file]\ndirectory = zlib\n"

    assert lost_keys(before, after) == {"extra": {"mine": "1"}}


def test_lost_keys_of_nothing_dropped():
    text = "[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.0\n"

    assert lost_keys(text, text) == {}


def test_lost_keys_keeps_the_new_values_untouched():
    before = "[wrap-git]\ndirectory = foo\nrevision = old\n"
    after = "[wrap-git]\ndirectory = foo\nrevision = new\n"

    assert lost_keys(before, after) == {}


def test_restore_keeps_comments_and_new_values_and_puts_the_lost_keys_back():
    after = (
        "[wrap-file]\n"
        "# a comment that must survive\n"
        "directory = zlib\n"
        "wrapdb_version = 1.3.1\n"
        "source_hash = newhash\n"
    )
    lost = {"wrap-file": {"diff_files": "a.diff", "patch_directory": "zlib-patches"}}

    restored = restore_keys(after, lost)

    assert restored == (
        "[wrap-file]\n"
        "# a comment that must survive\n"
        "directory = zlib\n"
        "wrapdb_version = 1.3.1\n"
        "source_hash = newhash\n"
        "diff_files = a.diff\n"
        "patch_directory = zlib-patches\n"
    )


def test_restore_recreates_a_gone_section_at_the_end():
    after = "[wrap-file]\ndirectory = zlib\n"
    lost = {"extra": {"mine": "1"}}

    assert (
        restore_keys(after, lost)
        == "[wrap-file]\ndirectory = zlib\n[extra]\nmine = 1\n"
    )


def test_restore_of_nothing_keeps_the_text():
    text = "[wrap-file]\ndirectory = zlib\n"
    assert restore_keys(text, {}) == text


def _stale_tree(tmp_path, **patch_files):
    """A downloaded wrap with a patch_directory; patch_files maps relative path -> content."""
    wrap_text = (
        "[wrap-git]\n"
        "directory = foo\n"
        "url = https://x/foo\n"
        "revision = main\n"
        "patch_directory = foo-patches\n"
    )
    wrap_path = _write(tmp_path, "subprojects/foo.wrap", wrap_text)
    (tmp_path / "subprojects" / "foo").mkdir()
    wrap = read_wraps(tmp_path)[0]
    for relative, content in patch_files.items():
        _write(tmp_path, f"subprojects/packagefiles/foo-patches/{relative}", content)
    return wrap, wrap_path


def test_stale_copies_of_a_differing_file(tmp_path):
    wrap, _ = _stale_tree(tmp_path, **{"a.diff": "from packagefiles\n"})
    _write(tmp_path, "subprojects/foo/a.diff", "different\n")

    assert stale_copies(tmp_path, wrap) == ["a.diff"]


def test_stale_copies_of_a_missing_copy(tmp_path):
    wrap, _ = _stale_tree(tmp_path, **{"deep/b.diff": "patch\n"})

    assert stale_copies(tmp_path, wrap) == ["deep/b.diff"]


def test_stale_copies_when_all_are_equal(tmp_path):
    wrap, _ = _stale_tree(tmp_path, **{"a.diff": "same\n", "b.diff": "same too\n"})
    _write(tmp_path, "subprojects/foo/a.diff", "same\n")
    _write(tmp_path, "subprojects/foo/b.diff", "same too\n")

    assert stale_copies(tmp_path, wrap) == []


def test_stale_copies_when_not_downloaded(tmp_path):
    wrap_text = (
        "[wrap-git]\n"
        "directory = foo\n"
        "url = https://x/foo\n"
        "revision = main\n"
        "patch_directory = foo-patches\n"
    )
    _write(tmp_path, "subprojects/foo.wrap", wrap_text)
    _write(tmp_path, "subprojects/packagefiles/foo-patches/a.diff", "patch\n")
    wrap = read_wraps(tmp_path)[0]

    assert wrap.downloaded is False
    assert stale_copies(tmp_path, wrap) == []


def test_stale_copies_without_a_patch_directory(tmp_path):
    _write(
        tmp_path,
        "subprojects/bar.wrap",
        "[wrap-git]\ndirectory = bar\nurl = https://x/bar\nrevision = main\n",
    )
    (tmp_path / "subprojects" / "bar").mkdir()
    wrap = read_wraps(tmp_path)[0]

    assert stale_copies(tmp_path, wrap) == []


@pytest.mark.parametrize("address, version", [
    ("https://wrapdb.mesonbuild.com/v1/projects/google-benchmark/1.4.1/1/get_zip", "1.4.1-1"),
    ("https://wrapdb.mesonbuild.com/v2/some_lib_1.2.11-5/get_patch", "1.2.11-5"),
    ("https://example.org/v1/projects/google-benchmark/1.4.1/1/get_zip", ""),
], ids=["v1", "v2", "elsewhere"])
def test_an_old_wrap_says_its_version_in_the_address_of_its_patch(tmp_path, address, version):
    _write(tmp_path, "subprojects/a.wrap", f"[wrap-file]\ndirectory = a-1\npatch_url = {address}\n")
    (wrap,) = read_wraps(tmp_path)
    assert (wrap.version, wrap.wrapdb) == (version, bool(version))


def test_a_build_that_fails_in_one_library_of_wrapdb_only(tmp_path):
    (tmp_path / "subprojects").mkdir()
    for name, version in (("catch2", "wrapdb_version = 3.2.0-1\n"), ("own", "")):
        (tmp_path / "subprojects" / f"{name}.wrap").write_text(f"[wrap-file]\ndirectory = {name}-1\n{version}")
    wraps = read_wraps(tmp_path)
    inside, outside = "../subprojects/catch2-1/a.hpp:4:1: error: no", "../src/a.cpp:4:1: fatal error: no"
    named = lambda *lines: getattr(fails_in(lines, wraps), "name", None)  # noqa: E731
    assert named("FAILED: x", inside, inside) == "catch2"
    assert named(r"C:\p\subprojects\catch2-1\a.hpp(4): error C2039: no") == "catch2"
    assert named(inside, outside) is None and named() is None and named("../subprojects/catch2-1/a.hpp:4:1: warning: error-prone") is None
    assert named("../subprojects/own-1/a.hpp:4:1: error: no") is None


_NO_MESON_BUILD = "meson.build:72:19: ERROR: Subproject exists but has no meson.build file."


def test_a_subproject_without_its_meson_build_names_the_wrap_whose_patch_files_were_not_copied(tmp_path):
    _stale_tree(tmp_path, **{"meson.build": "project('foo')\n"})

    said = with_the_patch_files(_NO_MESON_BUILD, lambda: tmp_path)

    assert said[0] == _NO_MESON_BUILD
    assert len(said) == 2
    assert said[1].startswith("foo: ") and "Copy Patch Files" in said[1]


def test_no_hint_when_the_patch_files_are_there_or_for_another_line(tmp_path):
    _stale_tree(tmp_path, **{"meson.build": "project('foo')\n"})
    looked = []

    assert with_the_patch_files("ERROR: other", lambda: looked.append(1) or tmp_path) == ["ERROR: other"]
    assert looked == []  # the disk is read for that error only
    _write(tmp_path, "subprojects/foo/meson.build", "project('foo')\n")
    assert with_the_patch_files(_NO_MESON_BUILD, lambda: tmp_path) == [_NO_MESON_BUILD]


def test_a_folder_downloaded_before_its_wrap_changed_is_known(tmp_path):
    _write(tmp_path, "subprojects/foo.wrap", "[wrap-git]\nrevision = 1\n")
    _write(tmp_path, "subprojects/foo/meson.build", "")
    asked = lambda: made_of_another_wrap(read_wraps(tmp_path)[0])  # noqa: E731
    assert not asked()  # a folder of the user's own: Meson wrote no hash there
    hashed = hashlib.sha256(b"[wrap-git]\nrevision = 1\n").hexdigest()
    _write(tmp_path, "subprojects/foo/.meson-subproject-wrap-hash.txt", hashed + "\n")
    assert not asked()
    (tmp_path / "subprojects/foo.wrap").write_bytes(b"[wrap-git]\r\nrevision = 1\r\n")
    assert not asked()  # as Meson reads it
    _write(tmp_path, "subprojects/foo.wrap", "[wrap-git]\nrevision = 2\n")
    assert asked()
