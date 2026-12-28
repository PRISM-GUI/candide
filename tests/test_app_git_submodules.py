"""What the window offers for the submodules of a project."""

import pytest

from candide.core.trust import Trust
from git_help import commit, git, made, shown


@pytest.fixture
def cloned(tmp_path, monkeypatch):
    settings = tmp_path / "gitconfig"
    settings.write_text('[protocol "file"]\n\tallow = always\n[user]\n\tname = T\n\temail = t@example.com\n')
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(settings))
    library = made(tmp_path / "library", lib_h="int one;\n")
    origin = made(tmp_path / "origin", a_txt="a\n")
    git(origin, "submodule", "add", library.as_uri(), "lib")
    commit(origin, "a library")
    git(tmp_path, "clone", origin.as_uri(), "cloned")
    Trust().trust(tmp_path / "cloned")
    return tmp_path / "cloned"


def _offered(window, words):
    return lambda: window.of_there.value and words in window.of_text.value


def test_the_empty_ones_are_fetched_from_the_line_above_the_files(cloned):
    with shown(cloned) as (window, app):
        app.wait_until(_offered(window, "keeps another one in lib"), 10)
        window.of_yes.value += 1
        app.wait_until(lambda: (cloned / "lib/lib.h").exists() and "as the project asks" in window.status.value, 15)
        app.wait_until(lambda: "submodule" not in window.of_text.value or not window.of_there.value, 5)


def test_what_cannot_be_fetched_goes_to_a_terminal(cloned, monkeypatch):
    with shown(cloned) as (window, app):
        app.wait_until(_offered(window, "keeps another one in lib"), 10)
        (cloned.parent / "library").rename(cloned.parent / "gone")
        typed = []
        monkeypatch.setattr(window._setup, "do", typed.append)
        window.of_yes.value += 1
        app.wait_until(_offered(window, "were not all fetched: "), 15)
        window.of_yes.value += 1
        app.wait_until(lambda: typed, 5)
        assert typed[0].command == "git submodule update --init --recursive"


@pytest.mark.parametrize(("line", "is_it"), [
    ("    {root}/lib", True), ("make: *** lib: No such file or directory.  Stop.", True), ("cc -I{root}/lib -c a.c", False), ("  {root}/library is empty", False),
])  # fmt: skip
def test_a_build_that_stops_on_an_empty_one_says_so(cloned, line, is_it):
    with shown(cloned) as (window, app):
        app.wait_until(_offered(window, "keeps another one in lib"), 10)
        output = window.core.output
        run = output.start("cmake -S . -B b", "build")
        output.write(run, ["CMake Error at CMakeLists.txt:4 (add_subdirectory):", "  The source directory", "", line.replace("{root}", str(cloned)), "", '  Could not find a package configuration file provided by "coap-3" with any of', "  the following names:"])
        output.finish(run, "exited with code 1", "error")
        app.wait_until(lambda: window.fl_build.value, 5)
        assert (window.fl_build_text.value == "The build needs lib, a git submodule that is not fetched yet") is is_it


def test_a_header_that_an_empty_one_brings_is_not_to_be_installed(cloned):
    with shown(cloned) as (window, app):
        app.wait_until(_offered(window, "keeps another one in lib"), 10)
        output = window.core.output
        run = output.start("ninja -C b", "build")
        output.write(run, ["a.cpp:1:10: fatal error: lib/lib.h: No such file or directory", "    1 | #include <lib/lib.h>"])
        output.finish(run, "exited with code 1", "error")
        app.wait_until(lambda: window.fl_build.value, 5)
        assert window.fl_build_text.value == "lib/lib.h is not found: the submodule lib brings it, and is not fetched yet"
        assert not window.fl_build_lacks.value
