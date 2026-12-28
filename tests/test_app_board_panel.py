"""The Board panel, with a pseudo-terminal for the board's serial port and fake tools."""

import os

import prism
import pytest

from candide.app import build_window
from candide.core import serial_port
from candide.core.board import Board
from candide.core.core import open_workspace
from candide.core.serial_port import SPEEDS, Port
from candide.ui import board_window
from plugins.test_fpga_load import _asked, project  # noqa: F401  (a fixture)

pytestmark = pytest.mark.skipif(not serial_port._POSIX, reason="no termios there")


@pytest.fixture
def plugged(monkeypatch):
    """What the system says is there."""
    there = {"ports": [], "plugged": False}
    monkeypatch.setattr(board_window, "ports", lambda: list(there["ports"]))
    monkeypatch.setattr(board_window, "is_plugged", lambda _usb: there["plugged"])
    monkeypatch.setattr(board_window, "_LOOKS", 0.05)
    return there


@pytest.fixture
def opened(plugged):
    windows = []

    def open_it(root):
        window = build_window(open_workspace(root))
        showing = prism.headless(window, timeout=60)
        window.app = showing.__enter__()
        windows.append((window, showing))
        return window

    yield open_it
    for window, showing in windows:
        showing.__exit__(None, None, None)
        window.close()


@pytest.fixture
def end(plugged):
    """The board's end of its serial port."""
    end, port = os.openpty()
    plugged["ports"] = [Port("/dev/ttyS_other"), Port(os.ttyname(port), "0403:6015", "ULX3S")]
    plugged["plugged"] = True
    yield end
    os.close(end)
    os.close(port)


def test_a_project_without_a_board_has_no_board_panel(tmp_path, opened):
    window = opened(tmp_path)
    assert "board" in window.core.panels.held_back and "panel.board" not in window._menu_bar._there()
    window._post(lambda: window.core.board.show(Board("Mine", load="mine.load")))
    window.app.wait_until(lambda: "panel.board" in window._menu_bar._there(), 10)
    assert window.bo_title.value == "Mine" and window.bo_loads.value and not window.bo_flashes.value and not window.bo_choice.value
    assert not window.bo_builds.value, "no build command: the Build button is not there"
    assert "board" in window._menu_bar._there() and "flash" not in window._menu_bar._there()
    window._post(lambda: window.core.board.show(Board("Mine", build="mine.build", load="mine.load")))
    window.app.wait_until(lambda: window.bo_builds.value, 10)


@pytest.mark.parametrize("speed", [250000, 74880, 9600])
def test_a_board_whose_port_has_a_speed_of_its_own_opens(tmp_path, opened, speed):
    window = opened(tmp_path)
    window._post(lambda: window.core.board.show(Board("Mine", speed=speed)))
    window.app.wait_until(lambda: window.bo_speed.value == str(speed), 10)
    assert window.bo_speed.options == [str(each) for each in sorted({*SPEEDS, speed})]


def test_the_panel_says_the_board_and_how_full_its_chip_is(project, opened, plugged):  # noqa: F811
    window = opened(project)
    assert window.bo_title.value == "ULX3S"
    assert "board" in [entry["name"] for entry in window.layout.auto_hidden]
    window.app.wait_until(lambda: window.bo_plugged.value == "not plugged in", 10)
    plugged["plugged"] = True
    window.app.wait_until(lambda: window.bo_plugged.value == "plugged in", 10)
    window._post(lambda: window._board._run("build"))
    window.app.wait_until(lambda: window.bo_note.value.startswith("7.0 % of the chip's logic used"), 20)
    window._post(window._board.write_flash)
    window.app.wait_until(lambda: window.tm_confirm.open, 10)
    assert "flash of the ULX3S" in window.tm_confirm_text.value and "openFPGALoader" not in _asked(project)


def test_what_the_board_writes_is_shown_and_a_line_is_sent(project, opened, end):  # noqa: F811
    window = opened(project)
    window.app.wait_until(lambda: window.bo_port.value.endswith("ULX3S"), 10)
    with pytest.raises(ValueError, match="the user opens it in the Board panel"):
        window.core.commands.run("board.serial")
    window._post(window._board._open)
    window.app.wait_until(lambda: window.bo_listen.text == "Close" and not window.bo_state.value, 10)
    os.write(end, b"\x1b[32mLiteX\x1b[0m BIOS\r\nlitex> ")
    window.app.wait_until(lambda: window.bo_unfinished.value == "litex> ", 10)
    assert window.bo_lines.text.rstrip("\n") == "LiteX BIOS"
    assert window.core.commands.run("board.serial") == "LiteX BIOS\nlitex> "
    window._post(lambda: window._board._send("help"))
    window.app.wait_until(lambda: os.read(end, 100) == b"help\r", 10)
    for label, sent in {"LF": b"on\n", "CR LF": b"on\r\n", "No ending": b"on"}.items():
        window._post(window._board._next_ending)
        window.app.wait_until(lambda label=label: window.bo_ending.text == label, 10)
        window._post(lambda: window._board._send("on"))
        window.app.wait_until(lambda sent=sent: os.read(end, 100) == sent, 10)
    window._post(lambda: window._board._menu_chosen("Clear"))
    window.app.wait_until(lambda: not window.bo_lines.text and not window.core.serial.lines, 10)


def test_the_port_in_use_stays_chosen_while_the_board_is_away(project, opened, plugged, end):  # noqa: F811
    window = opened(project)
    window.app.wait_until(lambda: window.bo_port.value.endswith("ULX3S"), 10)
    window._post(window._board._open)
    window.app.wait_until(lambda: window.bo_listen.text == "Close", 10)
    device = window.core.serial.device
    plugged["ports"] = [Port("/dev/ttyS_other")]
    window.app.wait_until(lambda: window.bo_port.value == os.path.basename(device), 10)
    assert window.core.serial.device == device


def test_without_a_port_it_says_so(project, opened, plugged):  # noqa: F811
    window = opened(project)
    window.app.wait_until(lambda: window.bo_port.value == board_window.NO_PORT, 10)
    window._post(window._board._open)
    window.app.wait_until(lambda: "No serial port is there" in window.bo_state.value, 10)
    assert not window.core.serial.device


def test_the_numbers_the_board_writes_are_drawn(project, opened, end):  # noqa: F811
    window = opened(project)
    window.app.wait_until(lambda: window.bo_port.value.endswith("ULX3S"), 10)
    window._post(window._board._open)
    window.app.wait_until(lambda: window.bo_listen.text == "Close" and not window.bo_state.value, 10)
    os.write(end, b"perature:2\r\nready\r\n")
    window.app.wait_until(lambda: "ready" in window.bo_lines.text, 10)
    assert not window.bo_numbers.value
    os.write(end, b"temperature:21.5,humidity:40\r\ntemperature:22,humidity:41\r\n")
    window.app.wait_until(lambda: window.bo_numbers.value, 10)
    window._post(lambda: window._board._draw_or_not(True))
    window.app.wait_until(lambda: window.bo_drawn.value and window.bo_plot.series_count() == 2, 10)
    os.write(end, b"temperature:23,humidity:42\r\n")
    window.app.wait_until(lambda: window.bo_plot.series_len(0) == 3, 10)
    window._post(lambda: window._board._menu_chosen("Clear"))
    window.app.wait_until(lambda: window.bo_plot.series_count() == 0, 10)
