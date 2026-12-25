"""rustup's programs: each of `cargo`, `rustfmt` or `rust-analyzer` it puts on the PATH only starts the one of the
toolchain, which may not be there."""

from __future__ import annotations

import functools
import pathlib
import subprocess

_SECONDS = 10


def is_proxy(program: str) -> bool:
    path = pathlib.Path(program)
    rustup = path.with_name("rustup" + path.suffix)
    try:
        return path.stem != "rustup" and rustup.samefile(path)
    except OSError:
        return False


def real(program: str) -> str:
    """The toolchain's own program; when it has none, the path where it is not."""
    try:
        return _real(program)
    except LookupError:
        return str(pathlib.Path(program).with_name("not-in-the-toolchain") / pathlib.Path(program).name)


@functools.cache  # a failure is not kept: the component may be added next
def _real(program: str) -> str:
    """Asked from the home folder: a project may name a toolchain, which rustup would download."""
    path = pathlib.Path(program)
    asked = [str(path.with_name("rustup" + path.suffix)), "which", path.stem]
    try:
        done = subprocess.run(asked, cwd=pathlib.Path.home(), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise LookupError(program) from error
    if done.returncode != 0:
        raise LookupError(program)
    return done.stdout.strip()
