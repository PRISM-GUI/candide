"""What an agent changed in its worktree, as small hunks to keep or drop one by one.

The agent's version is its worktree as it is now. Keeping a hunk applies it to the user's
files; dropping it removes it from the agent's worktree. Both go through `git apply`."""

import re
import shutil
import tempfile
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from candide.agents.worktree import AgentWorktree, _message, _paths, working_path
from candide.plugins.git import Git

CONFLICT = "you changed these lines too"
_DIFF = ("-U0", "--no-renames", "--no-ext-diff", "--no-textconv", "--no-color")
_HUNK_LINE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@.*$", re.M)


@dataclass(frozen=True)
class Hunk:
    path: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    removed: tuple[str, ...]
    added: tuple[str, ...]
    patch: str
    # Lines the hunks already kept before this one added to the user's file.
    shift: int = 0


@dataclass(frozen=True)
class FileChanges:
    path: str
    kind: str
    hunks: tuple[Hunk, ...]
    conflicts: frozenset[int]


# --- parsing (pure) ---------------------------------------------------------------


def parse_hunks(diff: str) -> list[tuple[str, str, list[Hunk]]]:
    blocks = re.split(r"(?m)^(?=diff --git )", diff)
    return [_parse_file(block) for block in blocks if block.startswith("diff --git ")]


def _parse_file(block: str) -> tuple[str, str, list[Hunk]]:
    lines = block.splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.startswith("@@ ")]
    head = lines[: starts[0]] if starts else lines
    path = _path_of(lines[0])
    ends = [*starts[1:], len(lines)]
    hunks = [
        _parse_hunk(path, "".join(head), lines[start:end])
        for start, end in zip(starts, ends)
    ]
    return path, _kind_of(head), hunks


def _path_of(first_line: str) -> str:
    # Without renames both sides carry the same name, so the halves split evenly.
    both = first_line.removeprefix("diff --git ").rstrip("\n")
    length = (len(both) - 5) // 2
    return both[2 : 2 + length]


def _kind_of(head: list[str]) -> str:
    text = "".join(head)
    if "\nBinary files" in text or "\nGIT binary patch" in text:
        return "binary"
    if "\nnew file mode" in text:
        return "new"
    if "\ndeleted file mode" in text:
        return "deleted"
    return "modified"


def _parse_hunk(path: str, head: str, lines: list[str]) -> Hunk:
    old_start, old_count, new_start, new_count = _counts(lines[0])
    return Hunk(
        path=path,
        old_start=old_start,
        old_count=old_count,
        new_start=new_start,
        new_count=new_count,
        removed=_texts(lines[1:], "-"),
        added=_texts(lines[1:], "+"),
        patch=head + "".join(lines),
    )


def _counts(header: str) -> tuple[int, int, int, int]:
    old_start, old_count, new_start, new_count = _HUNK_LINE.match(header).groups()
    return (
        int(old_start),
        1 if old_count is None else int(old_count),
        int(new_start),
        1 if new_count is None else int(new_count),
    )


def _texts(lines: list[str], marker: str) -> tuple[str, ...]:
    return tuple(line[1:].rstrip("\n") for line in lines if line.startswith(marker))


# --- the agent's diff -------------------------------------------------------------


def changes(root: Path, wt: AgentWorktree) -> list[FileChanges]:
    root = Path(root).resolve()
    base = _base(root, wt)
    if base is None or not wt.path.is_dir():
        return []
    where = working_path(root, wt)
    files = [_file_changes(root, wt, *parsed) for parsed in _agent_diff(where, base)]
    return [file for file in files if file is not None]


def _base(root: Path, wt: AgentWorktree) -> str | None:
    code, out, _ = Git(root)._run(["git", "merge-base", "HEAD", wt.branch])
    return out.strip() if code == 0 and out.strip() else None


def _agent_diff(where: Path, base: str) -> list[tuple[str, str, list[Hunk]]]:
    git = Git(where)
    _, tracked, _ = git._run(["git", "diff", *_DIFF, "--relative", base])
    parsed = parse_hunks(tracked)
    # simplify: one git call per untracked file; batch them if a session adds thousands.
    return parsed + [_new_file(git, path) for path in _untracked(git)]


def _untracked(git: Git) -> list[str]:
    _, out, _ = git._run(["git", "ls-files", "--others", "--exclude-standard", "-z"])
    return _paths(out)


def _new_file(git: Git, path: str) -> tuple[str, str, list[Hunk]]:
    _, out, _ = git._run(["git", "diff", "--no-index", *_DIFF, "--", "/dev/null", path])
    [parsed] = parse_hunks(out) or [(path, "new", [])]
    return parsed


def _file_changes(
    root: Path, wt: AgentWorktree, path: str, kind: str, hunks: list[Hunk]
) -> FileChanges | None:
    if kind == "binary":
        pending = _binary_differs(root, working_path(root, wt), path)
        return FileChanges(path, kind, (), frozenset()) if pending else None
    states = _states(root, kind, hunks)
    shown = [(h, s) for h, s in states if s != "kept"]
    if not shown:
        return None
    conflicts = frozenset(i for i, (_, s) in enumerate(shown) if s == "conflict")
    return FileChanges(path, kind, tuple(h for h, _ in shown), conflicts)


def _states(root: Path, kind: str, hunks: list[Hunk]) -> list[tuple[Hunk, str]]:
    result: list[tuple[Hunk, str]] = []
    shift = 0
    for hunk in hunks:
        aimed = replace(hunk, shift=shift)
        state = _state(root, kind, aimed)
        result.append((aimed, state))
        if state == "kept":
            shift += hunk.new_count - hunk.old_count
    return result


def _state(root: Path, kind: str, hunk: Hunk) -> str:
    applies = _git_apply(root, root, _aim_forward(hunk), "--check")[0]
    if hunk.new_count == 0:
        # Taking lines out cannot be told from a conflict once they are gone.
        return "pending" if applies else "kept"
    if _is_kept(root, kind, hunk):
        return "kept"
    return "pending" if applies else "conflict"


def _is_kept(root: Path, kind: str, hunk: Hunk) -> bool:
    if hunk.old_count > 0:
        return _git_apply(root, root, hunk.patch, "--check", "-R")[0]
    return _inserted_at(root, kind, hunk)


def _inserted_at(root: Path, kind: str, hunk: Hunk) -> bool:
    # git apply finds a pure insertion by line number only, and finds it again anywhere
    # when undone, so a repeated line (a blank one) would look kept. Compare the lines.
    lines = _read_lines(root / hunk.path)
    start = hunk.old_start + hunk.shift
    wanted = list(hunk.added)
    if lines is None:
        return False
    return lines == wanted if kind == "new" else lines[start : start + len(wanted)] == wanted


def _read_lines(path: Path) -> list[str] | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None


def _binary_differs(root: Path, where: Path, path: str) -> bool:
    return _read_bytes(root / path) != _read_bytes(where / path)


def _read_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


# --- aiming one hunk's patch ------------------------------------------------------


def _aim_forward(hunk: Hunk) -> str:
    """git apply puts a pure insertion at its post-image line: point it at the user's file."""
    if hunk.old_count > 0:
        return hunk.patch
    return _retarget(hunk, hunk.old_start, hunk.old_start + hunk.shift + 1)


def _aim_reverse(hunk: Hunk) -> str:
    """Undoing a pure deletion puts it back at its pre-image line: point it at the worktree."""
    if hunk.new_count > 0:
        return hunk.patch
    return _retarget(hunk, hunk.new_start + 1, hunk.new_start)


def _retarget(hunk: Hunk, old_start: int, new_start: int) -> str:
    line = f"@@ -{old_start},{hunk.old_count} +{new_start},{hunk.new_count} @@"
    return _HUNK_LINE.sub(lambda _: line, hunk.patch, count=1)


# --- keep and drop ----------------------------------------------------------------


def keep(root: Path, wt: AgentWorktree, hunk: Hunk) -> tuple[bool, str]:
    root = Path(root).resolve()
    ok, _ = _git_apply(root, root, _aim_forward(hunk))
    return (True, "") if ok else (False, CONFLICT)


def drop(root: Path, wt: AgentWorktree, hunk: Hunk) -> tuple[bool, str]:
    root = Path(root).resolve()
    return _git_apply(root, working_path(root, wt), _aim_reverse(hunk), "-R")


def keep_binary(root: Path, wt: AgentWorktree, path: str) -> tuple[bool, str]:
    root = Path(root).resolve()
    source, target = working_path(root, wt) / path, root / path
    if not source.exists():
        target.unlink(missing_ok=True)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    return True, ""


def drop_binary(root: Path, wt: AgentWorktree, path: str) -> tuple[bool, str]:
    root = Path(root).resolve()
    where = working_path(root, wt)
    base = _base(root, wt)
    git = Git(where)
    code, _, _ = git._run(["git", "cat-file", "-e", f"{base}:./{path}"])
    if code != 0:
        (where / path).unlink(missing_ok=True)
        return True, ""
    code, out, err = git._run(["git", "checkout", base, "--", path])
    return (True, "") if code == 0 else (False, _message(out, err))


def keep_all(root: Path, wt: AgentWorktree) -> tuple[int, list[str]]:
    # simplify: the changes are recomputed after every keep so line shifts stay right;
    # fine for a review's few dozen hunks, batch per file if sessions grow far past that.
    kept = 0
    while True:
        files = changes(root, wt)
        next_keep = _first_keep(root, wt, files)
        if next_keep is None or not next_keep()[0]:
            return kept, sorted(f.path for f in files if f.conflicts)
        kept += 1


def _first_keep(root: Path, wt: AgentWorktree, files: list[FileChanges]):
    for file in files:
        if file.kind == "binary":
            return partial(keep_binary, root, wt, file.path)
        for index, hunk in enumerate(file.hunks):
            if index not in file.conflicts:
                return partial(keep, root, wt, hunk)
    return None


# --- git apply --------------------------------------------------------------------


def _git_apply(root: Path, where: Path, patch: str, *flags: str) -> tuple[bool, str]:
    """Apply a repository-relative-to-`root` patch inside `where` (root or its worktree twin)."""
    code, prefix, _ = Git(root)._run(["git", "rev-parse", "--show-prefix"])
    directory = [f"--directory={prefix.strip()}"] if code == 0 and prefix.strip() else []
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "hunk.diff"
        file.write_text(patch, encoding="utf-8", newline="")
        code, out, err = Git(where)._run(
            ["git", "apply", "--unidiff-zero", *flags, *directory, str(file)]
        )
    return code == 0, _message(out, err)
