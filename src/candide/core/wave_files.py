"""Waves another program made, read from a file the user opens."""

import os
import pathlib
import subprocess

from candide.core import fpga_tools
from candide.core.vcd import Waves, WavesError, read_vcd, waves_in

SUFFIXES = (".vcd", ".fst")
CONVERTER = "fst2vcd"
_NO_CONVERTER = f"an FST file is read with {CONVERTER}, which was not found: GTKWave has it, and so have the FPGA tools of Set Up Tools"


def read_waves(path: pathlib.Path, root: pathlib.Path) -> Waves:
    """`root`: the project, whose own programs are not run."""
    if not path.is_file():
        raise WavesError("there is no such file")
    return _read_fst(path, root) if path.suffix.lower() == ".fst" else read_vcd(path)


def _read_fst(path: pathlib.Path, root: pathlib.Path) -> Waves:
    converter = fpga_tools.program(CONVERTER, root)
    if converter is None:
        raise WavesError(_NO_CONVERTER)
    try:
        with subprocess.Popen(
            [converter, str(path.absolute())], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={**os.environ, **fpga_tools.environment()},
        ) as running:
            try:
                return waves_in(running.stdout)
            finally:
                running.kill()  # what is past the most that is shown is not made
    except OSError as error:
        raise WavesError(f"{CONVERTER} does not start: {error.strerror or error}") from error
    except WavesError as error:
        raise WavesError(f"{CONVERTER} found no waves to show in it ({error})") from error
