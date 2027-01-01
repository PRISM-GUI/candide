"""Downloading the FPGA tools for every project: for the window, which shows the address first, and for an agent, whose call the user allows."""

from __future__ import annotations

import threading
from collections.abc import Callable
from functools import partial

from candide.core import fpga_tools
from candide.core.core import Core
from candide.core.fpga_tools import Release, suite_dir
from candide.core.setup import INSTALL_FPGA_TOOLS

_ONE = threading.Lock()


def install(core: Core, release: Release, stopped: Callable[[], bool] = lambda: False) -> None:
    output = core.output
    run = output.start(f"Download {release.url}", "build", suite_dir().parent)

    def said(text: str) -> None:
        output.write(run, [text])
        core.post(partial(core.set_status, f"FPGA tools: {text}"))

    try:
        fpga_tools.install(release, said, stopped)
    except Exception as error:
        output.finish(run, str(error), "error")
        raise
    output.finish(run, "done", "muted")


def add_command(core: Core) -> None:
    @core.commands.command(INSTALL_FPGA_TOOLS, mutating=True)
    def install_tools() -> str:
        """Installs the FPGA tools for all the user's projects (oss-cad-suite: yosys, nextpnr, iverilog, verilator, ghdl, cocotb, sby,
        openFPGALoader), a download of about 0.7 GB. Says where they are when they are there already. Use it instead of a copy of your own."""
        with _ONE:
            if (suite_dir() / "bin").is_dir():
                return f"already there: {suite_dir() / 'bin'}"
            install(core, fpga_tools.latest(), lambda: core.closed)
        return f"installed: {suite_dir() / 'bin'}"
