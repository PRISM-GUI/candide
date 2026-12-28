"""What a MicroPython project is, without running anything: what it imports, what goes on its board, and the numbers of usual boards."""

import pytest

from candide.core.micropython import (
    MODULES, STUBS, USB, for_a_board, goes_on_a_board, imports, kind_of_board, made_for_a_board, searched_by_the_board, to_copy,
)


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("import machine\n", {"machine"}),
        ("import a, b as c\n", {"a", "b"}),
        ("from machine import Pin\n", {"machine"}),
        ("from a.b import c\n", {"a.b"}),
        ("import machine as m\n", {"machine"}),
        ("import utime  # the clock\n", {"utime"}),
        ("try:\n    import utime\nexcept ImportError:\n    import time\n", set()),  # it runs on the computer too
        ("# import machine\nprint(1)\n", set()),
        ("x = 'import machine'\n", set()),
        ("from . import helper\n", set()),
        ("", set()),
    ],
)
def test_the_names_a_file_imports(text, names):
    assert imports(text) == names


def test_a_module_of_a_board_is_not_a_package_of_pypi():
    assert {"machine", "rp2", "esp32", "utime", "ubluetooth"} <= MODULES
    assert {"network", "bluetooth", "neopixel", "zephyr", "dht", "stm", "micropython"}.isdisjoint(MODULES)


def test_the_numbers_of_the_usual_boards():
    assert {"2e8a:0005", "2e8a:0009", "303a:1001", "303a:4001", "10c4:ea60", "1a86:7523", "0403:6001", "f055:9800"} <= set(USB)


def test_each_kind_of_board_has_the_package_of_its_stubs():
    assert STUBS == {"rp2": "micropython-rp2-stubs", "esp32": "micropython-esp32-stubs", "stm32": "micropython-stm32-stubs"}


@pytest.mark.parametrize(("imported", "usb", "kind"), [
    ({"rp2"}, (), "rp2"),
    ({"esp32"}, (), "esp32"),
    ({"esp32.ulp"}, (), "esp32"),
    ({"esp", "espnow", "aioespnow"}, (), "esp32"),
    ({"pyb"}, (), "stm32"),
    ({"stm"}, (), "stm32"),
    ({"lcd160cr"}, (), "stm32"),
    ({"rp2", "esp32", "esp"}, (), "esp32"),
    ({"rp2", "pyb"}, ("303a:1001",), "rp2"),
    ({"machine", "utime"}, (), "rp2"),
    ({"machine"}, ("303a:1001",), "esp32"),
    ({"machine"}, ("f055:9800",), "stm32"),
    ({"machine"}, ("10c4:ea60", "2e8a:0005"), "rp2"),
    (set(), (), "rp2"),
])
def test_the_kind_of_board_comes_from_the_modules_then_from_the_ports(imported, usb, kind):
    assert kind_of_board(imported, usb) == kind


def test_the_ports_are_read_only_when_no_module_tells_the_kind():
    def ports():
        raise AssertionError("the ports were read")
        yield ""

    assert kind_of_board({"rp2"}, ports()) == "rp2"


def test_ports_that_can_be_read_once_only_tell_the_kind_too():
    assert kind_of_board((), iter(["0403:6001", "f055:9800"])) == "stm32"


def test_a_file_that_imports_machine_is_for_a_board():
    assert for_a_board({"main.py": "import machine\n"}.get, "main.py")


def test_a_module_of_a_board_that_a_dot_names_is_for_a_board():
    assert for_a_board({"main.py": "import esp32.ulp\n"}.get, "main.py")


def test_a_file_that_imports_a_module_which_imports_machine_is_for_a_board():
    files = {"main.py": "import helper\n", "helper.py": "from machine import Pin\n"}
    assert for_a_board(files.get, "main.py")


def test_a_file_that_imports_only_what_this_computer_has_is_for_no_board():
    assert not for_a_board({"main.py": "import os\nimport network\nimport bluetooth\n"}.get, "main.py")


@pytest.mark.parametrize("module", ["machine.py", "machine/__init__.py"])
def test_a_module_the_project_has_is_its_own_and_not_micropython_s(module):
    assert not for_a_board({"main.py": "import machine\n", module: "SPEED = 1\n"}.get, "main.py")


def test_a_cycle_of_imports_ends():
    files = {"main.py": "import a\n", "a.py": "import b\n", "b.py": "import a\nimport utime\n"}
    assert for_a_board(files.get, "main.py")
    assert not for_a_board({"main.py": "import a\n", "a.py": "import main\n"}.get, "main.py")


@pytest.mark.parametrize("found", ["helper.py", "lib/helper.py", "src/helper.py"])
def test_a_module_of_the_project_is_found_beside_it_at_the_top_in_lib_and_in_src(found):
    assert for_a_board({"src/main.py": "import helper\n", found: "import machine\n"}.get, "src/main.py")


def test_a_file_that_is_not_there_is_for_no_board():
    assert not for_a_board({}.get, "main.py")


def test_the_files_of_a_flat_project_go_at_their_own_paths():
    files = {"main.py", "boot.py", "lib/sensor.py", "data/values.json"}
    assert to_copy(files) == [
        ("boot.py", "boot.py"), ("data/values.json", "data/values.json"), ("lib/sensor.py", "lib/sensor.py"), ("main.py", "main.py"),
    ]


def test_the_base_is_the_folder_that_holds_main_or_boot():
    files = {"src/main.py", "src/sensor.py", "README.md", "docs/notes.py"}
    assert to_copy(files) == [("src/main.py", "main.py"), ("src/sensor.py", "sensor.py")]


@pytest.mark.parametrize("folder", [".private", "examples", "tests"])
def test_a_main_that_is_not_the_program_s_moves_nothing(folder):
    assert not made_for_a_board([f"{folder}/main.py"], 9)
    assert to_copy({f"{folder}/main.py", f"{folder}/token.json", "app.py"}) == [("app.py", "app.py")]


def test_a_main_two_folders_down_does_not_move_the_base():
    files = {"src/app/main.py", "src/app/sensor.py"}
    assert to_copy(files) == [("src/app/main.py", "src/app/main.py"), ("src/app/sensor.py", "src/app/sensor.py")]


def test_what_is_neither_a_program_nor_data_a_program_reads_is_left_out():
    files = {"main.py", "main.pyi", "keys/server.key", "certs/site.pem", "picture.jpg", "notes.md", "song.mp3"}
    assert to_copy(files) == [("main.py", "main.py"), ("picture.jpg", "picture.jpg")]


@pytest.mark.parametrize(
    "folder", ["tests", "test", "docs", "doc", "examples", "example", "typings", "build", "dist", "node_modules", "__pycache__", "venv", "env"]
)
def test_a_folder_that_holds_no_program_of_the_board_is_left_out(folder):
    assert to_copy({"main.py", f"{folder}/thing.py"}) == [("main.py", "main.py")]


@pytest.mark.parametrize(
    "name", ["setup.py", "conftest.py", "noxfile.py", "manifest.py", "package.json", "requirements.txt", "requirements-dev.txt", "test_main.py"]
)
def test_what_is_no_part_of_the_program_and_lies_at_the_top_is_left_out(name):
    assert to_copy({"main.py", name}) == [("main.py", "main.py")]


def test_what_lies_behind_a_name_that_begins_with_a_dot_is_left_out():
    assert to_copy({"main.py", ".candide/values.json", "lib/.hidden.py", ".config.json"}) == [("main.py", "main.py")]


def test_a_project_with_no_main_keeps_its_top():
    assert to_copy({"app.py", "lib/sensor.py"}) == [("app.py", "app.py"), ("lib/sensor.py", "lib/sensor.py")]


@pytest.mark.parametrize(("mine", "looked_at", "built", "known"), [
    (["main.py"], 100, False, True), (["software/main.py"], 100, True, True), (["tests/main.py"], 100, False, False), (["a/b/main.py"], 100, False, False),
    (["a.py", "b.py"], 6, False, True), (["a.py", "b.py"], 7, False, False), (["a.py"], 1, True, False), ([], 0, False, False),
])
def test_a_project_is_for_a_board_by_what_starts_it_or_by_most_of_its_files(mine, looked_at, built, known):
    assert made_for_a_board(mine, looked_at, built=built) is known


@pytest.mark.parametrize(("path", "text", "goes"), [
    ("hello.py", "import time\nprint(1)\n", True), ("upload.py", "import serial.tools\n", False), ("tests/pins.py", "print(1)\n", False), ("new.py", "print(1)\n", False),
])
def test_a_plain_file_of_a_project_for_a_board_runs_there(path, text, goes):
    assert goes_on_a_board(["main.py", "hello.py", "upload.py", "tests/pins.py"], path, text) is goes


@pytest.mark.parametrize(("files", "folders"), [
    (["main.py", "util.py"], []),
    (["main.py", "lib/ssd1306.py"], ["lib"]),
    (["README.md", "src/main.py", "src/lib/ssd1306.py", "lib/other.py"], ["src", "src/lib"]),
    (["blink.py", "library/a.py"], []),
])
def test_the_folders_where_the_board_looks_for_a_module(files, folders):
    assert searched_by_the_board(files) == folders
