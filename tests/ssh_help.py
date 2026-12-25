"""An `ssh` that runs its command on this machine, for the tests: "box" is a folder. No test reaches a real machine."""

import json
import os
import subprocess
from pathlib import Path

from conftest import write_program

_CODE = """
import json, os, pathlib, subprocess, sys, time
box = pathlib.Path({box!r})
argv = sys.argv[1:]
with open(box / "calls.jsonl", "a", encoding="utf-8") as calls:
    calls.write(json.dumps(argv) + chr(10))
rest = argv
while rest and rest[0].startswith("-") and rest[0] != "--":
    rest = rest[2 if rest[0] in ("-o", "-p") else 1:]
rest = rest[1:] if rest[0] == "--" else rest
host, command = rest[0], " ".join(rest[1:])
refusal = box / "refusal"
if refusal.exists():
    print(refusal.read_text(), file=sys.stderr)
    sys.exit(255)
there = subprocess.Popen(["sh", "-c", command], cwd=box / "home", env={{**os.environ, "HOME": str(box / "home"), "SHELL": "/bin/sh"}})
while there.poll() is None:
    if (box / "cut").exists():
        there.kill()
        sys.exit(255)
    time.sleep(0.01)
sys.exit(there.returncode)
"""


class Box:
    """The other machine: `clone` is there a clone of the project."""

    def __init__(self, folder: Path, project: Path):
        self.folder, self.home = folder, folder / "home"
        self.clone = self.home / "prog" / "it's a project"
        self.clone.parent.mkdir(parents=True)
        self.git(folder, "clone", "-q", str(project), str(self.clone))
        programs = folder / "programs"
        programs.mkdir()
        write_program(programs, "ssh", _CODE.format(box=str(folder)))
        self.path = str(programs)
        self.place = "box:~/prog/it's a project"

    @staticmethod
    def git(where: Path, *argv: str) -> str:
        return subprocess.run(["git", *argv], cwd=where, check=True, capture_output=True, text=True).stdout

    def calls(self) -> list[list[str]]:
        return [json.loads(line) for line in (self.folder / "calls.jsonl").read_text().splitlines()]

    def worktrees(self) -> list[Path]:
        return sorted((self.clone / ".candide" / "worktrees").glob("*"))

    def refuse(self, why: str) -> None:
        (self.folder / "refusal").write_text(why)

    def cut(self) -> None:
        """Every connection is lost, and none can be made."""
        self.refuse("ssh: connect to host box port 22: No route to host")
        (self.folder / "cut").touch()

    def back(self) -> None:
        for name in ("refusal", "cut"):
            (self.folder / name).unlink(missing_ok=True)


def make_box(tmp_path_factory, monkeypatch, project: Path) -> Box:
    box = Box(tmp_path_factory.mktemp("box"), project)
    monkeypatch.setenv("PATH", box.path + os.pathsep + os.environ["PATH"])
    return box
