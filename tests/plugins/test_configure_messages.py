"""Errors of a build that cannot be set up, as Meson 1.11 and CMake 4.3 really say them."""

from candide.plugins.configure_messages import configure_errors, says_where

MODULE = """\
CMake Error at /usr/share/cmake/Modules/FindPackageHandleStandardArgs.cmake:290 (message):
  Could NOT find ZLIB: Found unsuitable version "1.3.1", but required is at
  least "99" (found /usr/lib64/libz.so, )
Call Stack (most recent call first):
  /usr/share/cmake/Modules/FindPackageHandleStandardArgs.cmake:652 (_FPHSA_FAILURE_MESSAGE)
  /usr/share/cmake/Modules/FindZLIB.cmake:242 (find_package_handle_standard_args)
  CMakeLists.txt:3 (find_package)


-- Configuring incomplete, errors occurred!"""
PACKAGE = """\
\x1b[31mCMake Error at sub/CMakeLists.txt:5 (find_package):
  By not providing "FindNope.cmake" in CMAKE_MODULE_PATH this project has
  asked CMake to find a package configuration file provided by "Nope", but
  CMake did not find one.

  Could not find a package configuration file provided by "Nope" with any of
  the following names:

    Nope.cps

\x1b[0m
-- Configuring incomplete, errors occurred!"""
PARSE = """\
CMake Error at CMakeLists.txt:2:
  Parse error.  Function missing ending ")".  End of file reached.

"""


def _said(root, text, folder="b", source="."):
    facts = configure_errors(text.splitlines(), root, root / folder, root / source)
    return [(fact.location.path, fact.location.range.start.line + 1, fact.location.range.start.character, fact.message) for fact in facts]


def _files(root, *paths):
    for path in paths:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).touch()


def test_meson_from_where_it_runs_and_from_the_build_folder(tmp_path):
    _files(tmp_path, "meson.build", "sub/meson.build")
    assert _said(tmp_path, 'sub/meson.build:1:4: ERROR: Dependency "nothere" not found (tried pkg-config and cmake)') == [
        ("sub/meson.build", 1, 4, 'Dependency "nothere" not found (tried pkg-config and cmake)')
    ]
    assert _said(tmp_path, '../meson.build:2:0: ERROR: Unknown function "foo".\n../meson.build:2:0: ERROR: Unknown function "foo".') == [
        ("meson.build", 2, 0, 'Unknown function "foo".')
    ]


def test_cmake_at_the_line_of_the_project_that_asked(tmp_path):
    _files(tmp_path, "pc/CMakeLists.txt", "pc/sub/CMakeLists.txt")
    assert _said(tmp_path, MODULE, source="pc") == [
        ("pc/CMakeLists.txt", 3, 0, 'Could NOT find ZLIB: Found unsuitable version "1.3.1", but required is at least "99" (found /usr/lib64/libz.so, )')
    ]
    ((path, line, _column, said),) = _said(tmp_path, PACKAGE, source="pc")
    assert (path, line) == ("pc/sub/CMakeLists.txt", 5) and said.endswith('provided by "Nope", but CMake did not find one.')
    assert _said(tmp_path, PARSE, source="pc") == [("pc/CMakeLists.txt", 2, 0, 'Parse error.  Function missing ending ")".  End of file reached.')]
    assert len(_said(tmp_path, f"{MODULE}\n{PARSE}", source="pc")) == 2


def test_nothing_at_a_file_that_is_not_the_projects(tmp_path):
    _files(tmp_path, "subprojects/s/meson.build")
    said = 'subprojects/s/meson.build:2:0: ERROR: no\n//server/share/meson.build:1:0: ERROR: no\n../../meson.build:1:0: ERROR: no\nmeson.build:1:0: ERROR: no'
    assert _said(tmp_path, said) == _said(tmp_path, MODULE) == []
    assert says_where(PACKAGE.splitlines()) and says_where(said.splitlines()) and not says_where(["CMake Error: CMAKE_C_COMPILER not set"])
