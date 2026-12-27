"""What is read of a sketch: its main file, its board, its serial speed, and what arduino-cli says."""

import pytest

from candide.plugins.arduino_sketch import (
    ArduinoError, board_of, installed_boards, installed_platforms, main_file, said_board, speed_of, usage, usual_boards, with_board,
)


def test_the_main_file_has_the_name_of_the_folder_or_is_alone(tmp_path):
    root = tmp_path / "blink"
    root.mkdir()
    assert main_file(root) is None
    (root / "other.ino").write_text("")
    assert main_file(root).name == "other.ino"
    (root / "more.ino").write_text("")
    assert main_file(root) is None
    (root / "more.ino").unlink()
    (root / "other.ino").unlink()
    for name in ("..ino", "...ino", ".ino", "-a.ino", "a b.ino"):  # arduino-cli takes none of them
        (root / name).write_text("")
    assert main_file(root) is None
    (root / "blink.ino").write_text("")
    assert main_file(root).name == "blink.ino"


def test_the_usual_boards_have_names_of_their_own():
    assert len(usual_boards()) == 6 and len({board.title for board in usual_boards().values()}) == 6
    assert board_of("arduino:avr:nano:cpu=atmega328old").title == "Arduino Nano (old bootloader)"
    assert board_of("arduino:avr:mega:cpu=atmega1280").title == "Arduino Mega 2560"
    assert board_of("esp32:esp32:esp32").title == "esp32:esp32:esp32" and board_of("arduino:renesas_uno:minima").platform == "arduino:renesas_uno"


@pytest.mark.parametrize("wrong", ["", "uno", "arduino:avr", "a:b:c d", "-b:a:c;rm", "a:b:c\nx: y", "a:b:c:cpu"])
def test_what_is_no_board_is_refused(wrong):
    with pytest.raises(ArduinoError, match="no name of a board"):
        board_of(wrong)


def test_the_board_is_the_one_of_the_default_profile_or_alone():
    assert said_board("default_fqbn: arduino:avr:uno").title == "Arduino Uno"
    profile = "profiles:\n  mine:\n    fqbn: arduino:avr:mega\ndefault_fqbn: arduino:avr:uno\ndefault_profile: mine\n"
    assert said_board(profile).title == "Arduino Mega 2560"
    assert said_board("") is None and said_board("default_port: /dev/ttyACM0") is None and said_board("default_profile: gone") is None
    endless = "a: &a [x, x, x, x]\n" + "".join(f"{b}: &{b} [*{a}, *{a}, *{a}, *{a}]\n" for a, b in zip("abcdefghijklmnop", "bcdefghijklmnopq"))
    for wrong in ("a: [", "- a", f"{endless}default_fqbn: *q", f"{endless}default_profile: *q", "default_fqbn: 3", "default_fqbn: " + "[" * 5000):
        with pytest.raises(ArduinoError, match="sketch.yaml"):
            said_board(wrong)


def test_choosing_a_board_leaves_the_rest_of_the_file():
    text = "# mine\ndefault_fqbn: arduino:avr:uno\ndefault_port: /dev/ttyACM0\n"
    assert with_board(text, "arduino:avr:mega") == text.replace("uno", "mega")
    assert with_board("", "arduino:avr:mega") == "default_fqbn: arduino:avr:mega\n"
    assert with_board("default_port: COM3", "arduino:avr:mega") == "default_port: COM3\ndefault_fqbn: arduino:avr:mega\n"
    with pytest.raises(ArduinoError, match="profile mine"):
        with_board("default_profile: mine", "arduino:avr:mega")


def test_the_speed_is_the_one_the_sketch_opens_its_port_with():
    assert speed_of(["void a();", "  Serial.begin(115200);"]) == 115200 and speed_of(["Serial.begin(74880);"]) == 74880
    assert speed_of(["// Serial.begin(115200);"]) == speed_of(["Serial.begin(99999999);"]) == speed_of([f"Serial.begin({'9' * 5000});"]) == speed_of(["Serial.begin(0);"]) == 9600


def test_how_full_the_chip_is():
    lines = [
        "Sketch uses 1612 bytes (5%) of program storage space. Maximum is 32256 bytes.",
        "Global variables use 205 bytes (10%) of dynamic memory, leaving 1843 bytes for local variables. Maximum is 2048 bytes.",
    ]
    assert usage(lines) == "5.0 % of the flash used, 10.0 % of the RAM"
    assert usage([]) == "" and usage(["Sketch uses 12 bytes."]) == ""


def test_what_arduino_cli_has_installed():
    report = '{"platforms": [{"id": "arduino:avr", "installed_version": "1.8.8"}, {"id": "arduino:sam", "installed_version": ""}]}'
    assert installed_platforms(report) == {"arduino:avr"} and installed_platforms('{"platforms": null}') == set()
    assert installed_platforms("") is None
    boards = installed_boards('{"boards": [{"name": "Arduino UNO", "fqbn": "arduino:avr:uno"}, {"name": "Due", "fqbn": "arduino:sam:due"}, {"name": "x"}]}')
    assert [board.title for board in boards] == ["Arduino Uno", "Due"] and installed_boards("no") == []
