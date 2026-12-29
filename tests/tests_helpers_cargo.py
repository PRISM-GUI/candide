"""A small Rust project: a library, two programs, an example, tests that pass and fail; and a wait for cargo to be asked about it."""

import os
import shutil
import subprocess
import time

import pytest

from candide.core.trust import Trust

MANIFEST = """[package]
name = "demo"
version = "0.1.0"
edition = "2021"

[features]
default = ["fast"]
fast = []
slow = []
"""
LIB = '''pub mod geo;

/// ```
/// assert_eq!(demo::add(1, 2), 3);
/// ```
pub fn add(a: i32, b: i32) -> i32 {
    a + b
}

#[cfg(test)]
mod tests {
    use super::add;

    #[test]
    fn adds() {
        assert_eq!(add(1, 2), 3);
    }

    #[test]
    fn fails() {
        println!("said it");
        assert_eq!(add(1, 2), 4);
    }

    #[test]
    #[ignore]
    fn later() {}
}
'''
MAIN = '''fn main() {
    let unused = 1;
    println!("3 = {}, slow: {}", demo::add(1, 2), cfg!(feature = "slow"));
}
'''
FILES = {
    "Cargo.toml": MANIFEST, "src/lib.rs": LIB, "src/main.rs": MAIN,
    "src/geo.rs": "#[cfg(test)]\nmod tests {\n    #[test]\n    fn in_geo() {}\n}\n",
    "examples/hello.rs": 'fn main() {\n    println!("hello");\n}\n',
    "tests/whole.rs": "#[test]\nfn adds() {\n    assert_eq!(demo::add(2, 2), 4);\n}\n",
}


def _runs():
    return shutil.which("cargo") is not None and subprocess.run(["cargo", "--version"], capture_output=True).returncode == 0


def _has_miri() -> bool:
    """Miri is a component of a nightly toolchain; asked with RUSTUP_AUTO_INSTALL=0, which downloads nothing."""
    if not _runs() or shutil.which("rustup") is None:
        return False
    asked = ["rustup", "which", "--toolchain", "nightly", "cargo-miri"]
    return subprocess.run(asked, capture_output=True, env={**os.environ, "RUSTUP_AUTO_INSTALL": "0"}).returncode == 0


needs_cargo = pytest.mark.skipif(not _runs(), reason="needs cargo")
needs_miri = pytest.mark.skipif(not _has_miri(), reason="needs Miri, in a nightly toolchain")


def gdb_works() -> bool:
    """False without rust-gdb, and in a container that forbids ptrace: no debugger can stop a program there."""
    if shutil.which("rust-gdb") is None or shutil.which("gdb") is None:
        return False
    if os.name == "nt":  # rustup's rust-gdb is a shell script, which Windows cannot start: it needs lldb-dap there
        return False
    run = subprocess.run(["gdb", "-batch", "-ex", "run", "/bin/true"], capture_output=True, text=True, check=False)
    return "Operation not permitted" not in run.stdout + run.stderr


def make_project(root, trusted=True, **more):
    for name, text in {**FILES, **more}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    if trusted:
        Trust().trust(root)
    return root


def looked_at(core, seconds=20):
    """The model, once cargo was asked."""
    end = time.monotonic() + seconds
    while not (model := core.commands.run("cargo.model")).targets:
        assert time.monotonic() < end, "cargo was not asked"
        time.sleep(0.02)
    return model
