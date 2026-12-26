"""Which target uses which, as real builds say it."""

import pathlib
import shutil

import pytest

from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins.build_model import Target
from candide.plugins.target_links import links_of, uses_in_ninja

FOLDER = pathlib.Path("/p/b")


def _target(name, *files):
    return Target(name, "", f"{name}@id", tuple(str(FOLDER / file) for file in files))


def test_the_statements_of_ninja_say_it():
    targets = [_target("app", "bin/my app"), _target("util", "libutil.so.1"), _target("gen", "g.h"), _target("notes", "n.txt")]
    text = """
build all: phony bin/my$ app n.txt
build bin/my$ app.p/main.c.o: c_COMPILER ../main.c || g.h
 DEPFILE = x
build bin/my$ app: c_LINKER bin/my$ app.p/main.c.o | libutil.so.1.p/libutil.so.1.symbols $
    /usr/lib64/libm.so
build libutil.so.1: c_LINKER libutil.so.1.p/u.c.o
build n.txt: CUSTOM_COMMAND ../a$:b.txt | bin/my$ app
"""
    uses = uses_in_ninja(text, targets, FOLDER)
    assert links_of(targets, "app", uses) == (["gen", "util"], ["notes"]) and links_of(targets, "util", uses) == ([], ["app"])
    with pytest.raises(ValueError, match="no target named 'nope'"):
        links_of(targets, "nope", uses)


MESON = """project('p', 'c')
gen = custom_target('gen', output: 'g.h', command: ['touch', '@OUTPUT@'])
base = static_library('base', 'b.c', gen)
util = library('util', 'u.c', link_with: base)
app = executable('app', 'e.c', dependencies: declare_dependency(link_with: util))
custom_target('after', output: 'x', command: [app])
"""
CMAKE = """cmake_minimum_required(VERSION 3.20)
project(p C)
add_custom_command(OUTPUT g.h COMMAND ${CMAKE_COMMAND} -E touch g.h)
add_custom_target(gen DEPENDS g.h)
add_library(base STATIC b.c)
add_dependencies(base gen)
add_library(util SHARED u.c)
target_link_libraries(util PRIVATE base)
add_executable(app e.c)
target_link_libraries(app util)
add_custom_target(after COMMAND app)
"""


@pytest.mark.timeout(120)
@pytest.mark.parametrize("system, file, text", [("meson", "meson.build", MESON), ("cmake", "CMakeLists.txt", CMAKE)])
def test_a_real_build_says_what_uses_what(tmp_path, system, file, text):
    if not all(map(shutil.which, (system, "ninja", "cc"))):
        pytest.skip(f"needs {system}, ninja and a C compiler")
    (tmp_path / file).write_text(text, encoding="utf-8")
    for name, code in (("e.c", "int main(void) { return 0; }"), ("b.c", "int b;"), ("u.c", "int u;")):
        (tmp_path / name).write_text(code + "\n", encoding="utf-8")
    Trust().trust(tmp_path)
    core = open_workspace(tmp_path)
    try:
        assert core.commands.run(f"{system}.setup", name="build").exit_code == 0
        links = {name: core.commands.run(f"{system}.links", target=name) for name in ("base", "util", "app")}
    finally:
        core.close()
    assert "gen" in links["base"].uses and "util" in links["base"].used_by
    assert links["util"].uses[0] == "base" and links["util"].used_by == ["app"]
    assert "util" in links["app"].uses and links["app"].used_by == ["after"]


@pytest.mark.timeout(120)
@pytest.mark.parametrize("system, file, text, option", [("meson", "meson.build", "project('p')\n", "buildtype"), ("cmake", "CMakeLists.txt", "cmake_minimum_required(VERSION 3.20)\nproject(p C)\n", "CMAKE_BUILD_TYPE")])
def test_what_two_build_folders_do_not_have_alike(tmp_path, system, file, text, option):
    if not all(map(shutil.which, (system, "ninja", "cc"))):
        pytest.skip(f"needs {system}, ninja and a C compiler")
    (tmp_path / file).write_text(text, encoding="utf-8")
    Trust().trust(tmp_path)
    core = open_workspace(tmp_path)
    try:
        for name, kind in (("one", "debug"), ("same", "debug"), ("two", "release")):
            assert core.commands.run(f"{system}.setup", name=name, buildtype=kind).exit_code == 0
        assert core.commands.run(f"{system}.compare_folders", name="one", other="same") == []
        differ = {name: (one, two) for name, one, two in core.commands.run(f"{system}.compare_folders", name="one", other="two")}
        with pytest.raises(ValueError, match="no .* build folder named 'nope'"):
            core.commands.run(f"{system}.compare_folders", name="nope", other="two")
    finally:
        core.close()
    assert tuple(value.lower() for value in differ[option]) == ("debug", "release")
