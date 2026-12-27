"""A Zephyr program debugged in the emulator of its board: the build's command as Zephyr 4.5 writes it, and the real QEMU and gdb where
they are."""

import shutil
import sys
import time

import pytest
from plugins.test_board_emulated import _built, _wait

from candide.core.breakpoints import Breakpoints
from candide.dap.session import DebugSession
from candide.plugins import mcu_debug, zephyr_emulator

QEMU = "qemu-system-arm -cpu cortex-m4 -machine mps2-an386 -vga none"
CONSOLE = "-pidfile qemu.pid -chardev stdio,id=con,mux=on -serial chardev:con -mon chardev=con,mode=readline -nographic -icount shift=7,align=off,sleep=off -rtc clock=vm -net none"
NINJA = f"""build zephyr/qemu.dtb: CUSTOM_COMMAND
  COMMAND = cd /b && /opt/{QEMU} -machine dumpdtb=/b/qemu.dtb -display none -serial none -monitor none
build zephyr/CMakeFiles/run_qemu: CUSTOM_COMMAND zephyr/zephyr.elf
  COMMAND = cd /b && /opt/{QEMU} {CONSOLE} -kernel /b/zephyr/zephyr.elf
build zephyr/CMakeFiles/debugserver_qemu: CUSTOM_COMMAND zephyr/zephyr.elf
  COMMAND = cd "/b c" && /usr/bin/cmake -E echo $$x && /opt/{QEMU} {CONSOLE} -S -gdb tcp::1234 -kernel "/b c/zephyr/zephyr.elf"
"""


def test_the_emulator_is_held_by_a_pipe_and_its_console_goes_to_the_debugger():
    shell, option, _script, name, *words = zephyr_emulator.argv(NINJA)
    assert (shell, option, name) == ("sh", "-c", "sh")
    assert " ".join(words) == (
        f"/opt/{QEMU} -chardev file,id=con,path=/dev/fd/3 -serial chardev:con -nographic -icount shift=7,align=off,sleep=on -rtc clock=vm "
        "-net none -S -gdb stdio -kernel /b c/zephyr/zephyr.elf -monitor none"
    )
    assert words[-3] == "/b c/zephyr/zephyr.elf"


@pytest.mark.parametrize("text", ["", "  COMMAND = cd /b && renode -gdb tcp::1 -S", '  COMMAND = cd /b && qemu-system-arm -S -gdb "', "  COMMAND = cd /b && qemu-system-arm -gdb tcp::1"])
def test_another_way_to_start_one_is_not_guessed_at(text):
    assert zephyr_emulator.argv(text) is None


def test_the_gdb_of_the_toolchain_is_taken_unless_the_project_brings_it_or_it_cannot_read_the_program(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(zephyr_emulator, "_reads", lambda gdb, program: asked.append(gdb) or "bad" not in gdb)
    monkeypatch.setattr(zephyr_emulator, "find", lambda name, outside: f"/usr/bin/{name}" if name == "gdb" else None)
    of = lambda path: zephyr_emulator.gdb(f"A:STRING=1\nCMAKE_GDB:FILEPATH={path}\n", tmp_path / "zephyr.elf", [tmp_path])
    assert of("/opt/arm-gdb") == "/opt/arm-gdb"
    assert of(tmp_path / "gdb") == "/usr/bin/gdb" and str(tmp_path / "gdb") not in asked
    assert of("/opt/bad") == "/usr/bin/gdb"
    assert zephyr_emulator.gdb("", tmp_path / "zephyr.elf", []) == "/usr/bin/gdb"


@pytest.mark.skipif(sys.platform == "win32" or not (shutil.which("qemu-system-arm") and shutil.which("arm-none-eabi-gcc")), reason="needs qemu-system-arm and arm-none-eabi-gcc")
def test_a_program_that_writes_is_debugged_with_what_it_says_among_the_debugger_s_lines(tmp_path, monkeypatch):
    monkeypatch.setattr("plugins.test_board_emulated.MAIN", """#define UART ((volatile unsigned *)0x40004000)
int main(void) {
    UART[4] = 16;
    UART[2] = 1;
    for (const char *each = "hello from the board\\n"; *each; each++) UART[0] = *each;
    return 0;
}
""")
    program = _built(tmp_path, 0)
    if (gdb := zephyr_emulator.gdb("", program, [])) is None:
        pytest.skip("no gdb here knows ARM")
    text = f'  COMMAND = cd /b && {shutil.which("qemu-system-arm")} {QEMU.partition(" ")[2]} {CONSOLE} -S -gdb tcp::1234 -kernel {program}'
    states, said, breakpoints = [], [], Breakpoints()
    breakpoints.toggle("main.c", 5)
    launch = mcu_debug.launch(program, zephyr_emulator.argv(text))
    session = DebugSession(mcu_debug.adapter(gdb).command, tmp_path, None, launch, breakpoints, tmp_path, states.append, said.extend, reads_only=True, helper="gdb")
    try:
        session.start()
        _wait(lambda: states and states[-1].status in ("paused", "ended"))
        session.resume()
        _wait(lambda: states[-1].status == "paused" and states[-1].frames and states[-1].frames[0].name == "main")
        assert states[-1].text.startswith("Paused at main.c:6")
        time.sleep(0.5)
        assert "hello from the board" in said
    finally:
        session.stop()
