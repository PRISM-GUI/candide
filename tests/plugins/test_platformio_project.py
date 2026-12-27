"""A platformio.ini, read as pio reads it: its environments, the one built by default, and how full the chip is. Pure functions."""

from candide.plugins.platformio_project import Environment, default_name, environments, files_and_text, usage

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
    text = "[env]\nmonitor_speed = 57600\n[env:uno]\nboard = uno\n[env:nano]\nboard = nano\nmonitor_speed = fast\n[env:big]\nmonitor_speed = 999999999999\n[env:marlin]\nmonitor_speed = 250000\n"
    assert environments(text) == [
        Environment("uno", board="uno", speed=57600),
        Environment("nano", board="nano", speed=9600),
        Environment("big", speed=9600),
        Environment("marlin", speed=250000),
    ]
    assert environments("[env:uno]\nboard = uno\n") == [Environment("uno", board="uno")]


def _whole(files):
    return files_and_text(files.get, lambda: list(files))


def test_the_files_that_extra_configs_names_count_as_pio_reads_them():
    files = {
        "platformio.ini": "[platformio]\ndefault_envs = b\nextra_configs =\n  ini/*.ini\n  more.ini\n  not_there.ini\n[env]\nmonitor_speed = 1200\n[env:a]\nplatform = atmelavr\nboard = uno\n",
        "ini/x.ini": "[env:b]\nextends = env:a\nboard = nanoatmega328\n",
        "ini/deeper/y.ini": "[env:no]\nboard = no\n",
        "more.ini": "[platformio]\nextra_configs = last.ini\n[env:a]\nboard = megaatmega2560\n",
        "last.ini": "[env:c]\nextends = env:b\n[platformio]\ndefault_envs = c\n",
    }
    read, text = _whole(files)
    assert read == ["platformio.ini", "ini/x.ini", "more.ini", "last.ini"]
    assert environments(text) == [
        Environment("a", "atmelavr", "megaatmega2560", speed=1200), Environment("b", "atmelavr", "nanoatmega328", speed=1200), Environment("c", "atmelavr", "nanoatmega328", speed=1200),
    ]
    assert default_name(text) == "c"


def test_files_that_name_each_other_are_read_once_and_none_outside_the_project_is():
    files = {"platformio.ini": "[platformio]\nextra_configs = a.ini, ../b.ini, /etc/c.ini\n", "a.ini": "[platformio]\nextra_configs = platformio.ini\n", "../b.ini": "[env:b]\n", "/etc/c.ini": "[env:c]\n"}
    assert _whole(files)[0] == ["platformio.ini", "a.ini"]


def test_no_more_than_some_files_are_tried():
    tried = []
    named = "".join(f"  no{n}.ini\n" for n in range(5000))
    files_and_text(lambda path: tried.append(path) or (f"[platformio]\nextra_configs =\n{named}" if path == "platformio.ini" else None), list)
    assert len(tried) == 200


def test_a_broken_file_leaves_the_others():
    files = {"platformio.ini": "[platformio]\nextra_configs = a.ini\n  b.ini\n", "a.ini": "[env:a\n", "b.ini": "[env:b]\nboard = uno\n"}
    assert environments(_whole(files)[1]) == [Environment("b", board="uno")]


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
