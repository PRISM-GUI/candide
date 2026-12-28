"""Which folders of a project can be set up."""

import pathlib

import pytest

from candide.core.build_sources import chosen, made_from, named_in, sources_of

CMAKE = "cmake_minimum_required(VERSION 3.20)\nproject(it CXX)\n"


def _made(root, **texts):
    files = []
    for path, text in texts.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
        files.append(path)
    return files


def _sources(root, texts, file="CMakeLists.txt"):
    return sources_of(root, _made(root, **texts), file)


BELOW = {
    "pc/CMakeLists.txt": CMAKE, "stm32/CMakeLists.txt": CMAKE, "stm32/lib/CMakeLists.txt": CMAKE, "parts/CMakeLists.txt": "add_library(x x.c)\n",
    "examples/one/CMakeLists.txt": CMAKE, "a/b/c/CMakeLists.txt": CMAKE, "third_party/fmt/CMakeLists.txt": CMAKE, "main.cpp": "",
    "-x/CMakeLists.txt": CMAKE, ".github/CMakeLists.txt": CMAKE,
}


def test_the_top_alone_when_it_has_the_file(tmp_path):
    assert _sources(tmp_path, {**BELOW, "CMakeLists.txt": CMAKE}) == (".",)


def test_those_below_that_are_projects_by_themselves(tmp_path):
    assert _sources(tmp_path, BELOW) == ("pc", "stm32", "examples/one")
    (tmp_path / "pc/.git").mkdir()  # a checkout of its own
    assert sources_of(tmp_path, list(BELOW), "CMakeLists.txt") == ("stm32", "examples/one")


def test_those_deeper_count_when_none_is_nearer(tmp_path):
    texts = {"code/samples/ble/CMakeLists.txt": CMAKE, "code/samples/blinky/CMakeLists.txt": CMAKE, "code/lib/CMakeLists.txt": "add_library(x x.c)\n",
             "code/samples/ble/part/CMakeLists.txt": CMAKE, "src/test/data/it/CMakeLists.txt": CMAKE, "Drivers/CMSIS/NN/CMakeLists.txt": CMAKE, "a/b/c/d/e/CMakeLists.txt": CMAKE}
    assert _sources(tmp_path, texts) == ("code/samples/ble", "code/samples/blinky")


@pytest.mark.parametrize("says", ['idf_component_register (SRCS "a.c")', 'set(COMPONENT_SRCS "a.c")\n\nregister_component()'])
def test_the_examples_of_a_component_of_esp_idf(tmp_path, says):
    texts = {"CMakeLists.txt": f"{says}\nproject(a)\n", "examples/one/CMakeLists.txt": CMAKE, "a.c": ""}
    assert _sources(tmp_path, texts) == ("examples/one",)
    assert _sources(tmp_path / "library", {**texts, "examples/one/CMakeLists.txt": ""}) == ()


def test_what_is_for_another_system_comes_last(tmp_path):
    """As the examples of Dear ImGui, of which the first by name is for Android."""
    texts = {f"examples/example_{name}/CMakeLists.txt": CMAKE for name in ("android_opengl3", "glfw_vulkan", "sdl3_wgpu", "androids")}
    assert _sources(tmp_path, texts) == tuple(f"examples/example_{name}" for name in ("androids", "glfw_vulkan", "sdl3_wgpu", "android_opengl3"))


@pytest.mark.parametrize("other", ["pyproject.toml", "meson.build", "Makefile", "top.vhd", "blink/blink.ino"])
def test_none_when_the_project_is_something_else(tmp_path, other):
    assert _sources(tmp_path, {**BELOW, other: ""}) == ()


def test_a_library_that_zephyr_can_use_too_is_built_from_its_top(tmp_path):
    """As wolfSSL and LVGL, cloned."""
    (tmp_path / ".git").mkdir()
    assert _sources(tmp_path, {"zephyr/module.yml": "", "CMakeLists.txt": CMAKE, "cmake/consumer/CMakeLists.txt": CMAKE}) == (".",)


@pytest.mark.parametrize(("makefile", "sources"), [
    ("# make release\n.PHONY: release\nrelease:\n\t./debian/release.sh repo\n", ("src",)),
    ("app: main.o\n", ()),
    ("all:\n\t$(CC) $(FILES)\n", ()),
    ("all:\n\tg++ -o app $(FILES)\n", ()),
    ("include rules\n", ()),
    ("all:\n\tcd src && cmake .\n", ()),
])  # fmt: skip
def test_a_makefile_that_only_runs_scripts_does_not_say_how_it_is_built(tmp_path, makefile, sources):
    """As that of Raspberry Pi's imager, which packs its releases."""
    assert _sources(tmp_path, {"Makefile": makefile, "src/CMakeLists.txt": CMAKE, "src/a.c": ""}) == sources


def test_the_application_of_a_zephyr_module(tmp_path):
    files = {"zephyr/module.yml": "build:\n  cmake: .\n", "CMakeLists.txt": "add_subdirectory(drivers)\n", "drivers/CMakeLists.txt": "zephyr_library()\n"}
    for name, text in (files | {"app/CMakeLists.txt": "project(app)\n", "tests/one/CMakeLists.txt": "project(trial)\n"}).items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    listed = ["CMakeLists.txt", "app/CMakeLists.txt", "drivers/CMakeLists.txt", "tests/one/CMakeLists.txt"]
    assert sources_of(tmp_path, listed, "CMakeLists.txt") == ("app",)
    assert sources_of(tmp_path, [name for name in listed if name != "app/CMakeLists.txt"], "CMakeLists.txt") == ("tests/one",)
    assert sources_of(tmp_path, listed[:1], "CMakeLists.txt") == ()  # a part of others' builds, as NXP's rpmsg-lite
    (tmp_path / "zephyr/samples/two").mkdir(parents=True)
    (tmp_path / "zephyr/samples/two/CMakeLists.txt").write_text("project(two)\n")
    (tmp_path / "zephyr/CMakeLists.txt").write_text("if(CONFIG_LITE)\n  project (lite C)\nendif()\n")
    assert sources_of(tmp_path, [listed[0], "zephyr/CMakeLists.txt", "zephyr/samples/two/CMakeLists.txt"], "CMakeLists.txt") == ("zephyr/samples/two",)
    (tmp_path / "CMakeLists.txt").write_text("project(all)\n")
    assert sources_of(tmp_path, listed, "CMakeLists.txt") == (".",)


def test_what_a_build_folder_is_made_from(tmp_path):
    (tmp_path / "it/pc").mkdir(parents=True)
    assert made_from(tmp_path / "it", (".",), str(tmp_path / "it/pc/..")) == "."
    assert made_from(tmp_path / "it", ("stm32", "pc"), str(tmp_path / "it/pc")) == "pc"
    assert made_from(tmp_path / "it", ("stm32", "pc"), str(tmp_path)) is made_from(tmp_path / "it", ("pc",), None) is None


def test_a_build_folder_that_names_another_computer_is_not_looked_for_there(tmp_path, monkeypatch):
    monkeypatch.setattr(pathlib.Path, "resolve", lambda *_: pytest.fail("the disk was asked"))
    assert made_from(tmp_path, (".", "pc"), r"\\server\share\pc") is None
    assert made_from(pathlib.PureWindowsPath(r"\\server\share"), (".", "pc"), "//server/share/pc") == "pc"  # the project is there


def test_the_one_to_set_up():
    assert chosen((".",), "") == "." and chosen(("pc",), "") == "pc" and chosen(("pc", "stm32"), "stm32") == "stm32"
    with pytest.raises(ValueError, match="say which folder to set up, as source: pc, stm32"):
        chosen(("pc", "stm32"), "")
    with pytest.raises(ValueError, match="there are pc"):
        chosen(("pc",), "../elsewhere")
    assert named_in(".", "build-debug") == "build-debug" and named_in("pc", "build-debug") == "pc/build-debug"
