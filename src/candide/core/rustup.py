"""rustup's programs: each of `cargo`, `rustfmt` or `rust-analyzer` it puts on the PATH only starts the one of the
toolchain, which may not be there."""

from __future__ import annotations

import functools
import pathlib
import shutil
import subprocess

_SECONDS = 10
INSTALL_MIRI = "rustup toolchain install nightly --component miri --component rust-src"


def beside(program: str) -> pathlib.Path:
    """rustup, which is put beside cargo, rustfmt and rust-analyzer."""
    path = pathlib.Path(program)
    return path.with_name("rustup" + path.suffix)


def is_proxy(program: str) -> bool:
    path = pathlib.Path(program)
    try:
        return path.stem != "rustup" and beside(program).samefile(path)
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


def lldb_views() -> list[str]:
    """The commands with which lldb shows a String, a Vec or an enum as Rust has them, not the parts they are made of: what `rust-lldb` gives it. They
    come with rustc."""
    if (found := shutil.which("rustc")) is None:
        return []
    folder = pathlib.Path(real(found) if is_proxy(found) else found).resolve().parent.parent / "lib/rustlib/etc"
    views = (("lldb_lookup.py", "command script import"), ("lldb_commands", "command source -s true"))  # the second one until Rust 1.90
    return [f'{command} "{folder / name}"' for name, command in views if (folder / name).is_file()]
