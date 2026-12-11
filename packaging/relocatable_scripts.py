"""Rewrites the console scripts of a bundled python so they find their python next to them.

pip writes each script's absolute interpreter path into its #! line: the build folder's, which
the app no longer has once bundled (an AppImage is mounted somewhere new on every launch).
"""

import pathlib
import sys

LAUNCHER = """#!/bin/sh
'''exec' "$(dirname -- "$(realpath -- "$0")")/{python}" "$0" "$@"
' '''
"""


def make_relocatable(bin_dir: pathlib.Path, python: str) -> list[str]:
    changed = []
    for script in sorted(bin_dir.iterdir()):
        if script.is_symlink() or not script.is_file():
            continue
        head = script.read_bytes()[:256]
        if not head.startswith(b"#!") or b"python" not in head.split(b"\n", 1)[0]:
            continue
        lines = script.read_text(encoding="utf-8").split("\n", 1)
        script.write_text(LAUNCHER.format(python=python) + (lines[1] if len(lines) > 1 else ""), encoding="utf-8")
        changed.append(script.name)
    return changed


if __name__ == "__main__":
    print(" ".join(make_relocatable(pathlib.Path(sys.argv[1]), sys.argv[2])))
