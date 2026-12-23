"""A small CMake project: a library, a program, a test that passes and one that fails."""

LISTS = """cmake_minimum_required(VERSION 3.20)
project(demo CXX)
option(WITH_X "Use X" ON)
set(MODE fast CACHE STRING "How")
set_property(CACHE MODE PROPERTY STRINGS fast slow)
add_library(util STATIC util.cpp)
add_executable(app main.cpp)
target_link_libraries(app util)
enable_testing()
add_test(NAME good COMMAND app)
add_test(NAME "bad (1)" COMMAND app 1)
"""


def make_project(root):
    (root / "CMakeLists.txt").write_text(LISTS)
    (root / "util.cpp").write_text("int util() { return 1; }\n")
    (root / "main.cpp").write_text(
        '#include <cstdio>\nint util();\nint main(int c, char**) { if (c > 1) puts("oh no"); return c - 2 + util(); }\n'
    )
    return root
