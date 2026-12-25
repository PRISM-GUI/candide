import pytest

from candide.core.wrapping import wraps


@pytest.mark.parametrize("path, prose", [
    ("doc/a.md", True), ("notes.TXT", True), ("LICENSE", True), ("a.py", False), ("CMakeLists.txt", False), ("requirements.txt", False), ("b", False),
])
def test_prose_wraps_and_code_does_not(path, prose):
    assert wraps(path, "prose") is prose
    assert wraps(path, "always") and not wraps(path, "never")
