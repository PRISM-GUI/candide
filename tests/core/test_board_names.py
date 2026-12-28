"""What the editor knows of a MicroPython board's names, and of what it is worth telling of a file: the names of the board are
no mistake, and what Candide cannot know of a file for the board is kept quiet."""

import pathlib

import pytest

from candide.core import tools
from candide.core.board_names import BoardNames, has_stubs, is_worth_telling, stubs_folder

NATIVE = 'import micropython\n\n\n@micropython.native\ndef f():\n    return 1\n'
ASM = 'import rp2\n\n\n@rp2.asm_pio()\ndef blink():\n    nop()\n    jmp(label("start"))\n'
VIPER = 'import micropython\n\n\n@micropython.viper\ndef f():\n    const(1)\n    ptr8(0)\n'
BROKEN = 'def blink(:\n    nop()\n'
BOARD_FILE = "import machine\nmachine.PWN\n"
OTHER = "nope()\n"
UNRESOLVED = 'Import "%s" could not be resolved'


@pytest.mark.parametrize(("code", "message", "line", "text", "for_board", "with_stubs", "told"), [
    # a file for the board, with its stubs: what the board has is no mistake
    ("reportUndefinedVariable", '"micropython" is not defined', 0, NATIVE, True, True, False),
    ("reportUndefinedVariable", '"nop" is not defined', 5, ASM, True, True, False),
    ("reportUndefinedVariable", '"label" is not defined', 6, ASM, True, True, False),
    ("reportMissingImports", UNRESOLVED % "machine", 0, "import machine\n", True, True, False),
    ("reportMissingImports", UNRESOLVED % "aioble", 0, "import aioble\n", True, True, False),
    ("reportMissingImports", UNRESOLVED % "umqtt.simple", 0, "import umqtt.simple\n", True, True, False),
    ("reportMissingImports", UNRESOLVED % "requests", 0, "import requests\n", True, True, True),
    ("reportAttributeAccessIssue", '"PWN" is not a known attribute of module "machine"', 1, BOARD_FILE, True, True, True),
    ("reportUndefinedVariable", '"nope" is not defined', 0, OTHER, True, True, True),
    # a file for the board without them: only the syntax and the names it cannot know
    ("", "Expected expression", 0, "x = (\n", True, False, True),
    ("reportUndefinedVariable", '"nope" is not defined', 0, OTHER, True, False, True),
    ("reportUndefinedVariable", '"nop" is not defined', 5, ASM, True, False, False),
    ("reportUndefinedVariable", '"const" is not defined', 5, VIPER, True, False, False),
    ("reportUndefinedVariable", '"ptr8" is not defined', 6, VIPER, True, False, False),
    ("reportAttributeAccessIssue", '"PWN" is not a known attribute of module "machine"', 1, BOARD_FILE, True, False, False),
    ("reportUnusedVariable", '"x" is not accessed', 0, "x = 1\n", True, False, False),
    # a file for the computer, with the board's stubs in place of the standard library
    ("", "Expected expression", 0, "x = (\n", False, True, True),
    ("reportUndefinedVariable", '"nope" is not defined', 0, OTHER, False, True, True),
    ("reportUndefinedVariable", '"const" is not defined', 5, ASM, False, True, True),
    ("reportAttributeAccessIssue", 'Cannot access attribute "size" for class "Config"', 0, "x\n", False, True, False),
    # and without them, where it is the standard library's own
    ("reportAttributeAccessIssue", 'Cannot access attribute "size" for class "Config"', 0, "x\n", False, False, True),
    ("reportUnusedVariable", '"x" is not accessed', 0, "x = 1\n", False, False, True),
    ("reportUndefinedVariable", '"micropython" is not defined', 0, NATIVE, False, False, True),
    # a text that does not parse holds no function decorated with asm_pio: its names are told
    ("reportUndefinedVariable", '"nop" is not defined', 1, BROKEN, True, True, True),
])
def test_what_the_editor_tells_of_a_problem(code, message, line, text, for_board, with_stubs, told):
    assert is_worth_telling(code, message, line, text, for_board=for_board, with_stubs=with_stubs) is told


def test_the_stubs_of_a_board_lie_beside_the_tools_environment():
    assert stubs_folder("esp32") == tools.tools_dir().parent / "stubs" / "micropython-esp32-stubs"


def test_the_stubs_of_a_kind_are_there_once_they_are_whole():
    folder = stubs_folder("rp2")
    assert not has_stubs("rp2")
    (folder / "stdlib").mkdir(parents=True)
    (folder / "machine.pyi").write_text("")
    assert not has_stubs("rp2")
    (folder / "stdlib" / "VERSIONS").write_text("")
    assert has_stubs("rp2") and not has_stubs("esp32")


def test_nothing_is_said_of_a_project_without_a_board():
    names = BoardNames()
    assert names.stubs is None and not names.there and not names.is_for_board("main.py")


def test_the_observers_hear_of_a_board_that_comes_or_of_stubs_that_do():
    names, told = BoardNames(), []
    stop = names.observe(lambda: told.append((names.there, names.stubs)))
    names.say(lambda _path: False, None)
    names.say(lambda _path: False, None)  # a board already said, and no stubs: nothing changed
    assert told == [(True, None)] and names.there
    folder = pathlib.Path("/stubs")
    names.say(lambda _path: True, folder)
    assert told[-1] == (True, folder) and names.is_for_board("main.py")
    names.say(lambda _path: True, folder, [folder / "lib"])
    assert len(told) == 3, "the folders the board searches are of what the editor reads"
    names.forget()
    assert told[-1] == (False, None) and not names.there and names.stubs is None
    stop()
    names.say(lambda _path: True, None)
    assert len(told) == 4


def test_the_names_are_known_by_the_stubs_or_by_the_projects_own():
    names = BoardNames()
    assert not names.are_known
    names.say(lambda _path: True, None)
    assert not names.are_known
    names.say(lambda _path: True, None, has_its_own=True)
    assert names.are_known
    names.say(lambda _path: True, pathlib.Path("/stubs"))
    assert names.are_known
