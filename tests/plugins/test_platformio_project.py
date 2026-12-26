"""A platformio.ini, read as pio reads it: its environments, the one built by default, and how full the chip is. Pure functions."""

from candide.plugins.platformio_project import Environment, default_name, environments, usage

INI = """[platformio]
default_envs = uno, nano

[env]
framework = arduino

[env:uno]
platform = atmelavr
board = uno
monitor_speed = 115200

[env:nano]
platform = atmelavr
board = nano
"""

RAM = "RAM:   [=         ]   9.2% (used 188 bytes from 2048 bytes)"
FLASH = "Flash: [          ]   2.9% (used 924 bytes from 32256 bytes)"


def test_the_environments_are_read_with_what_env_gives_them():
    assert environments(INI) == [
        Environment("uno", platform="atmelavr", board="uno", framework="arduino", speed=115200),
        Environment("nano", platform="atmelavr", board="nano", framework="arduino"),
    ]


def test_what_a_section_does_not_say_comes_from_env_and_the_speed_is_9600_without_a_number():
    text = "[env]\nmonitor_speed = 57600\n[env:uno]\nboard = uno\n[env:nano]\nboard = nano\nmonitor_speed = fast\n"
    assert environments(text) == [
        Environment("uno", board="uno", speed=57600),
        Environment("nano", board="nano", speed=9600),
    ]
    assert environments("[env:uno]\nboard = uno\n") == [Environment("uno", board="uno")]


def test_values_are_kept_as_written_and_broken_text_gives_no_environment():
    assert environments("[env:uno]\nboard = ${env.board}\n") == [Environment("uno", board="${env.board}")]
    assert environments("no section here") == []
    assert environments("[env:uno\nboard = uno") == []


def test_a_section_said_twice_is_not_broken():
    assert environments("[env:uno]\nboard = uno\n[env:uno]\nboard = nano\n") == [Environment("uno", board="nano")]


def test_the_default_is_the_first_of_default_envs_that_exists():
    assert default_name(INI) == "uno"
    text = "[platformio]\ndefault_envs = missing,\n    nano\n[env:uno]\n[env:nano]\n"
    assert default_name(text) == "nano"


def test_without_a_default_that_exists_the_first_environment_is_the_default():
    assert default_name("[env:nano]\n[env:uno]\n") == "nano"
    assert default_name("[platformio]\ndefault_envs = missing\n[env:uno]\n") == "uno"
    assert default_name("") == ""
    assert default_name("broken") == ""


def test_how_full_the_chip_is_is_read_from_the_two_lines_pio_prints():
    said = "flash 2.9% (924 of 32256 bytes), RAM 9.2% (188 of 2048 bytes)"
    assert usage([RAM, FLASH]) == said
    assert usage([FLASH, RAM]) == said
    assert usage([RAM]) == "RAM 9.2% (188 of 2048 bytes)"
    assert usage([FLASH]) == "flash 2.9% (924 of 32256 bytes)"
    assert usage([]) == ""
    assert usage(["something else entirely"]) == ""


def test_what_an_environment_extends_is_followed():
    text = "[env]\nplatform = native\n[a]\nextends = b, a\nboard = one\n[b]\nframework = arduino\nboard = two\n[env:it]\nextends = a\n"
    (it,) = environments(text)
    assert (it.platform, it.board, it.framework) == ("native", "one", "arduino")
    (it,) = environments("[a]\nplatform = native\n[b]\nplatform = atmelavr\n[env:it]\nextends = a, b\n")
    assert it.platform == "atmelavr"  # as `pio project config` says
