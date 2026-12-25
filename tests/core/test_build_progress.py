import pytest

from candide.core.build_progress import how_far


@pytest.mark.parametrize(("lines", "said"), [
    (["[1/120] Compiling C++ object a.o", "[37/120] Linking b", "a warning"], "37 of 120"),
    (["[ 42%] Building CXX object x.o"], "42 %"),
    (["[1/2]", "arr[3/4] = 1", "[note] nothing"], ""),
    ([], ""),
])
def test_the_last_line_that_counts_says_how_far(lines, said):
    assert how_far(lines) == said
