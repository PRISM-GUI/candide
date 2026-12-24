import pathlib

from candide.plugins.cmake_dependencies import Dependency, read_dependencies

LISTS = """include(FetchContent)
# FetchContent_Declare(old URL nowhere)
FetchContent_Declare(
  Catch2  # the tests
  GIT_REPOSITORY "https://github.com/catchorg/Catch2.git"
  GIT_TAG v3.5.0 # )
  GIT_SHALLOW TRUE)
fetchcontent_declare(zlib URL https://zlib.net/zlib.tar.gz URL_HASH SHA256=1)
if(X)
  CPMAddPackage("gh:fmtlib/fmt#10.1.0")
  CPMAddPackage(NAME json GITHUB_REPOSITORY nlohmann/json VERSION 3.11.2)
endif()
FetchContent_Declare(${OTHER} URL ${WHERE})
FetchContent_Declare(
"""


def test_what_the_files_declare(tmp_path):
    (tmp_path / "cmake").mkdir()
    (tmp_path / "cmake" / "deps.cmake").write_text(LISTS)
    (tmp_path / "notes.txt").write_text(LISTS)
    (tmp_path / "b" / "_deps" / "catch2-src").mkdir(parents=True)
    read = lambda path: path.read_text()
    found = read_dependencies(tmp_path, ["cmake/deps.cmake", "notes.txt"], tmp_path / "b", read)
    where = "cmake/deps.cmake"
    assert found == [
        Dependency("${OTHER}", "${WHERE}", "", where, 12, False),
        Dependency("Catch2", "https://github.com/catchorg/Catch2.git", "v3.5.0", where, 2, True),
        Dependency("fmt", "https://github.com/fmtlib/fmt", "10.1.0", where, 9, False),
        Dependency("json", "https://github.com/nlohmann/json", "3.11.2", where, 10, False),
        Dependency("zlib", "https://zlib.net/zlib.tar.gz", "", where, 7, False),
    ]
    assert read_dependencies(tmp_path, [where], None, lambda _path: None) == []


def test_a_name_that_climbs_out_is_no_folder(tmp_path):
    (tmp_path / "x-src").mkdir()
    (tmp_path / "b" / "_deps").mkdir(parents=True)
    said = lambda _path: "FetchContent_Declare(../../x URL u)"
    assert not read_dependencies(pathlib.Path(tmp_path), ["CMakeLists.txt"], tmp_path / "b", said)[0].downloaded
