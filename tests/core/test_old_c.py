import pytest

from candide.core.old_c import old_c, options

NEW_DEFAULT = "cc -Iincl -Wall -c ../src/a.c"
AS_C23 = [
    "../src/a.c:24:8: error: too many arguments to function ‘UTI_NR_vector’; expected 0, have 2",
    "../src/a.c:126:1: error: number of arguments doesn’t match prototype",
    "a.c:1:13: error: 'bool' cannot be defined via 'typedef'",
    "a.h:2:16: error: cannot use keyword ‘false’ as enumeration constant",
    "b.c:2:5: error: expected identifier or ‘(’ before ‘true’",
]


def warned(count, files):
    return [f"src/f{at % files}.c:{at + 1}:2: error: implicit declaration of function ‘f{at}’ [-Wimplicit-function-declaration]" for at in range(count)]


@pytest.mark.parametrize("line", AS_C23)
def test_c_from_before_c23_is_known_when_no_standard_is_named(line):
    found = old_c([NEW_DEFAULT, line])
    assert found.before_c23 and not found.allowed and found.words == "Build as C17"
    assert old_c([f"{NEW_DEFAULT} -std=gnu23", line]) is None


def test_what_is_a_mistake_of_new_code_is_left_as_it_is():
    said = ["a.cpp:3:1: error: too many arguments to function 'int f()'", "a.c:3:1: error: too many arguments to function ‘f’; expected 1, have 2", "a.c:1:1: error: unknown type name ‘bol’"]
    assert old_c(said) is None
    assert old_c(warned(4, 2)) is None and old_c(warned(9, 1)) is None


def test_many_errors_that_were_warnings_can_be_warnings_again():
    found = old_c(warned(6, 3))
    assert not found.before_c23 and "-Wno-error=implicit-function-declaration" in found.allowed and found.words == "Allow Them"
    both = old_c([NEW_DEFAULT, AS_C23[0], *warned(6, 3)])
    assert both.before_c23 and both.allowed and "warnings" in both.text


def test_the_options_keep_what_the_compiler_is_given_already():
    found = old_c([AS_C23[0], *warned(6, 3)])
    meson, cmake = options(found, "meson", ["-DA=1"]), options(found, "cmake", ["-DA=1", "-Wno-error=implicit-int"])
    assert meson["c_std"] == "gnu17" and meson["c_args"].startswith("['-DA=1', '-Wno-error=implicit-function-declaration'")
    assert cmake["CMAKE_C_STANDARD"] == "17" and cmake["CMAKE_C_FLAGS"].startswith("-DA=1 -Wno-error=implicit-int -Wno-error=implicit-function-declaration")
    assert options(old_c([AS_C23[0]]), "meson", ["-DA=1"]) == {"c_std": "gnu17"}
