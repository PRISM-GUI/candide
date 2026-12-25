import hashlib
import itertools
import os
from dataclasses import dataclass
from pathlib import Path

# Candide's own folder rule, so .candide never shows as a change in the user's tree.
from candide.core.core import _ignore_in_git
from candide.plugins import git_guard
from candide.plugins.git import Git


@dataclass(frozen=True)
class AgentWorktree:
    name: str
    path: Path
    branch: str


def create(root: Path, agent: str, elsewhere: bool = False) -> AgentWorktree:
    """`elsewhere`: its files will be those of another machine, whose programs git must not run."""
    root = Path(root).resolve()
    git = Git(root)
    if not git.available():
        raise ValueError(f"{root} is not a git repository")
    base = root / ".candide" / "worktrees"
    name = _free_name(root, agent)
    branch = f"agent/{name}"
    path = base / name
    base.mkdir(parents=True, exist_ok=True)
    _ignore_in_git(base.parent)
    if elsewhere:
        git_guard.check(dict(os.environ), root)
        git_guard.mark(path)
    code, out, err = Git(root, writes=path)._run(
        ["git", "worktree", "add", "-b", branch, str(path), "HEAD"]
    )
    if code != 0:
        git_guard.unmark(path)
        raise RuntimeError(_message(out, err) or "git worktree add failed")
    return AgentWorktree(name, path, branch)


def working_path(root: Path, wt: AgentWorktree) -> Path:
    """Where `root` is inside the worktree: the worktree holds the whole repository, and
    `root` may be a subfolder of it."""
    code, out, _ = Git(Path(root).resolve())._run(["git", "rev-parse", "--show-toplevel"])
    if code != 0:
        return wt.path
    try:
        relative = Path(root).resolve().relative_to(Path(out.strip()).resolve())
    except ValueError:
        return wt.path
    return wt.path / relative


def _free_name(root: Path, agent: str) -> str:
    root = Path(root).resolve()
    git = Git(root)
    base = root / ".candide" / "worktrees"
    for number in itertools.count(1):
        name = f"{agent}-{number}"
        branch = f"agent/{name}"
        path = base / name
        code, _, _ = git._run(
            ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"]
        )
        if not path.exists() and code != 0:
            return name
    raise AssertionError("unreachable")


def leftovers(root: Path) -> list[AgentWorktree]:
    root = Path(root).resolve()
    code, out, _ = Git(root)._run(
        ["git", "worktree", "list", "--porcelain", "-z"]
    )
    if code != 0:
        return []
    base = root / ".candide" / "worktrees"
    found = []
    for record in _parse_worktrees(out):
        value = record.get("worktree")
        branch_ref = record.get("branch")
        if not value or not branch_ref:
            continue
        branch = branch_ref.removeprefix("refs/heads/")
        if not branch.startswith("agent/"):
            continue
        path = Path(value).resolve()
        if path.is_relative_to(base):
            found.append(AgentWorktree(path.name, path, branch))
    return found


def _parse_worktrees(porcelain: str) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for field in porcelain.split("\0"):
        if not field:
            if current:
                records.append(current)
                current = {}
            continue
        key, _, value = field.partition(" ")
        if key == "worktree" and current:
            records.append(current)
            current = {}
        current[key] = value
    if current:
        records.append(current)
    return records


def changed_files(root: Path, wt: AgentWorktree) -> list[str]:
    root = Path(root).resolve()
    git_root = Git(root)
    paths: set[str] = set()
    code, base, _ = git_root._run(["git", "merge-base", "HEAD", wt.branch])
    if code == 0 and base.strip():
        code, out, _ = git_root._run(
            ["git", "diff", "--name-only", "-z", "--no-renames", base.strip(), wt.branch]
        )
        if code == 0:
            paths.update(_paths(out))
    if wt.path.is_dir():
        paths.update(_uncommitted(Git(wt.path)))
    return sorted(paths)


@dataclass(frozen=True)
class Unpublished:
    files: tuple[str, ...]
    fingerprint: str  # of the commit checked out and the content of what is not committed


def unpublished(wt: AgentWorktree, remotes: list[str]) -> Unpublished:
    """What pushing the branch with everything committed would publish on `remotes`: the files of the
    commits none of them has, the user's own included, and those not committed."""
    git = Git(wt.path)
    log = ["git", "log", "-m", "--format=", "--name-only", "-z", "--no-renames", "HEAD", "--not"]
    code, out, err = git._run([*log, *(f"--remotes={name}" for name in remotes)])
    head_code, head, head_err = git._run(["git", "rev-parse", "HEAD"])
    if code != 0 or head_code != 0:
        raise RuntimeError(_message(out, err + head_err) or "cannot read the branch's commits")
    waiting = sorted(_uncommitted(git))
    digest = hashlib.sha256(head.encode())
    for name in waiting:
        digest.update(f"\0{name}\0".encode() + _content(wt.path / name))
    committed = {name.strip("\n") for name in _paths(out)} - {""}
    return Unpublished(tuple(sorted(committed | set(waiting))), digest.hexdigest())


def _content(path: Path) -> bytes:
    if path.is_symlink():
        return b"link " + os.fsencode(os.readlink(path))
    return hashlib.sha256(path.read_bytes()).digest() if path.is_file() else b"gone"


def commit_all(wt: AgentWorktree, message: str) -> tuple[bool, str]:
    """Commits what the agent left uncommitted, if anything."""
    git = Git(wt.path)
    if not _uncommitted(git):
        return True, ""
    code, out, err = git._run(["git", "add", "-A"])
    if code != 0:
        return False, _message(out, err) or "git add failed"
    code, out, err = git._run(["git", "commit", "-m", message])
    return code == 0, _message(out, err) or ("" if code == 0 else "git commit failed")


def merge(root: Path, wt: AgentWorktree, session: str) -> tuple[bool, str]:
    root = Path(root).resolve()
    git_root = Git(root)
    blocked = _in_progress(git_root)
    if blocked:
        return False, f"the user's {blocked} is in progress"
    if not wt.path.is_dir():
        return False, "the worktree folder is missing; discard it"
    overlap = sorted(set(changed_files(root, wt)) & _uncommitted(git_root))
    if overlap:
        return False, "uncommitted changes in: " + ", ".join(overlap)
    committed, message = commit_all(wt, f"agent: {session}")
    if not committed:
        return False, message
    merging = Git(root, writes=wt.path)  # the hooks and filters it finds may be those it just brought
    before = merging._run(["git", "rev-parse", "HEAD"])[1].strip()
    code, out, err = merging._run(["git", "merge", "--no-ff", wt.branch])
    if code == 0:
        return True, "\n".join(filter(None, [_message(out, err), _unfiltered(root, wt, before)]))
    code, conflicts, _ = merging._run(
        ["git", "diff", "--name-only", "-z", "--no-renames", "--diff-filter=U"]
    )
    if _has_ref(git_root, "MERGE_HEAD"):
        merging._run(["git", "merge", "--abort"])
    names = _paths(conflicts) if code == 0 else []
    if names:
        return False, "conflict in: " + ", ".join(names)
    return False, _message(out, err) or "merge failed"


def _unfiltered(root: Path, wt: AgentWorktree, before: str) -> str:
    if not git_guard.is_marked(wt.path):
        return ""
    _, out, _ = Git(root, writes=wt.path)._run(["git", "diff", "--name-only", "-z", "--no-renames", "--diff-filter=d", "--relative", before, "HEAD"])
    return git_guard.note(dict(os.environ), root, _paths(out))


def discard(root: Path, wt: AgentWorktree) -> tuple[bool, str]:
    git = Git(Path(root).resolve(), writes=wt.path)
    code, out, err = git._run(
        ["git", "worktree", "remove", "--force", "--force", str(wt.path)]
    )
    if code != 0:
        return False, _message(out, err) or "git worktree remove failed"
    code, out, err = git._run(["git", "branch", "-D", wt.branch])
    git_guard.unmark(wt.path)
    if code != 0:
        return False, _message(out, err) or "git branch -D failed"
    return True, _message(out, err)


def _in_progress(git: Git) -> str | None:
    for ref, label in (
        ("MERGE_HEAD", "merge"),
        ("CHERRY_PICK_HEAD", "cherry-pick"),
        ("REVERT_HEAD", "revert"),
    ):
        if _has_ref(git, ref):
            return label
    for name in ("rebase-merge", "rebase-apply"):
        code, out, _ = git._run(["git", "rev-parse", "--git-path", name])
        if code != 0 or not out.strip():
            continue
        path = Path(out.strip())
        if not path.is_absolute():
            path = git.root / path
        if path.exists():
            return "rebase"
    return None


def _has_ref(git: Git, ref: str) -> bool:
    code, _, _ = git._run(["git", "rev-parse", "-q", "--verify", ref])
    return code == 0


def _uncommitted(git: Git) -> set[str]:
    paths: set[str] = set()
    for argv in (
        ["git", "diff", "--name-only", "-z", "--no-renames"],
        ["git", "diff", "--cached", "--name-only", "-z", "--no-renames"],
        ["git", "ls-files", "--others", "--exclude-standard", "-z", "--full-name"],
    ):
        code, out, _ = git._run(argv)
        if code == 0:
            paths.update(_paths(out))
    return paths


def _paths(text: str) -> list[str]:
    return [path for path in text.split("\0") if path]


def _message(out: str, err: str) -> str:
    return (out + err).strip()
