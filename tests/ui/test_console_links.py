import pathlib
import time

from candide.ui.console_links import find_links

ROOT = pathlib.Path("/ws")
BUILD = ROOT / "build"
ANY = lambda p: True  # noqa: E731


def links(text, bases=(BUILD,), exists=ANY):
    return find_links(text, list(bases), ROOT, exists)


def test_gcc_line_resolves_against_the_build_folder():
    line = "../src/a.c:3:5: error: expected ';'"
    assert links(line) == [(0, 14, "src/a.c:2:4")]


def test_meson_error_line():
    line = "meson.build:7:0: ERROR: Unknown function"
    assert links(line, bases=[ROOT]) == [(0, 15, "meson.build:6:0")]


def test_python_traceback_covers_from_the_quote_to_the_line_number():
    line = '  File "/ws/pkg/m.py", line 12, in f'
    assert links(line) == [(7, 30, "pkg/m.py:11:0")]
    assert line[7:30] == '"/ws/pkg/m.py", line 12'


def test_pytest_line():
    line = "tests/test_x.py:8: AssertionError"
    assert links(line, bases=[ROOT]) == [(0, 17, "tests/test_x.py:7:0")]


def test_generic_needs_an_existing_file():
    line = "see util.py:4"
    assert links(line, bases=[ROOT]) == [(4, 13, "util.py:3:0")]
    assert links(line, bases=[ROOT], exists=lambda p: False) == []


def test_path_outside_the_workspace_stays_absolute():
    line = "/usr/include/stdio.h:10:3: note: declared here"
    assert links(line) == [(0, 25, "/usr/include/stdio.h:9:2")]


def test_gcc_line_also_matched_by_generic_gives_one_link():
    assert len(links("../src/a.c:3:5: error: bad")) == 1


def test_first_base_wins():
    seen = {BUILD / "x.c", ROOT / "x.c"}
    assert links("see x.c:1", bases=[BUILD, ROOT], exists=lambda p: pathlib.Path(p) in seen) == [
        (4, 9, "build/x.c:0:0")
    ]


def test_missing_file_gives_no_link_for_any_finder():
    no = lambda p: False  # noqa: E731
    assert links("../src/a.c:3:5: error: bad", exists=no) == []
    assert links('File "/ws/m.py", line 1', exists=no) == []
    assert links("t.py:8: Error", exists=no) == []


def test_default_exists_reads_the_disk(tmp_path):
    (tmp_path / "real.py").write_text("")
    assert find_links("real.py:2 gone.py:3", [tmp_path], tmp_path) == [(0, 9, "real.py:1:0")]


def _fast(line):
    started = time.process_time()
    result = links(line, bases=[ROOT], exists=lambda p: False)
    assert time.process_time() - started < 3  # quadratic takes minutes
    return result


def test_long_lines_do_not_backtrack_quadratically():
    for unit in ("a.", 'File "', "x:", "a.c:", "a.b:1 ", "./", "a/"):
        assert _fast(unit * 50_000) == []


def test_exists_raising_oserror_means_no_link():
    def too_long(path):
        raise OSError(36, "File name too long")

    assert links("see util.py:4", bases=[ROOT], exists=too_long) == []


def test_msvc_line():
    assert links("../src/a.c(3,5): error C2143: syntax error") == [(0, 14, "src/a.c:2:4")]
