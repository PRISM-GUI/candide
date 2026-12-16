from dataclasses import dataclass
from pathlib import Path

from candide.plugins.git import Git


@dataclass(frozen=True)
class AgentWorktree:
    name: str
    path: Path
    branch: str


def create(root: Path, agent: str) -> AgentWorktree:
    root = Path(root).resolve()
    git = Git(root)
    if not git.available():
        raise ValueError(f"{root} is not a git repository")
    base = root / ".candide" / "worktrees"
    number = 1
    while True:
        name = f"{agent}-{number}"
        branch = f"agent/{name}"
        path = base / name
        code, _, _ = git._run(
            ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"]
        )
        if not path.exists() and code != 0:
            break
        number += 1
    base.mkdir(parents=True, exist_ok=True)
    ignore = base.parent / ".gitignore"
    if not ignore.exists():
        ignore.write_text("worktrees/\n")
    code, out, err = git._run(
        ["git", "worktree", "add", "-b", branch, str(path), "HEAD"]
    )
    if code != 0:
        raise RuntimeError(_message(out, err) or "git worktree add failed")
    return AgentWorktree(name, path, branch)


def leftovers(root: Path) -> list[AgentWorktree]:
    root = Path(root).resolve()
    code, out, _ = Git(root)._run(["git", "worktree", "list", "--porcelain"])
    if code != 0:
        return []
    base = root / ".candide" / "worktrees"
    found = []
    for block in out.strip().split("\n\n"):
        path = branch = None
        for line in block.splitlines():
            if line.startswith("worktree "):
                path = Path(line[len("worktree ") :]).resolve()
            elif line.startswith("branch "):
                branch = line[len("branch ") :].removeprefix("refs/heads/")
        if path is None or branch is None or not branch.startswith("agent/"):
            continue
        if path.is_relative_to(base):
            found.append(AgentWorktree(path.name, path, branch))
    return found


def changed_files(root: Path, wt: AgentWorktree) -> list[str]:
    root = Path(root).resolve()
    git_root = Git(root)
    paths: set[str] = set()
    code, base, _ = git_root._run(["git", "merge-base", "HEAD", wt.branch])
    if code == 0 and base.strip():
        code, out, _ = git_root._run(
            ["git", "diff", "--name-only", base.strip(), wt.branch]
        )
        if code == 0:
            paths.update(_lines(out))
    if wt.path.is_dir():
        paths.update(_uncommitted(Git(wt.path)))
    return sorted(paths)


def merge(root: Path, wt: AgentWorktree, session: str) -> tuple[bool, str]:
    root = Path(root).resolve()
    git_root = Git(root)
    git_wt = Git(wt.path)
    overlap = sorted(set(changed_files(root, wt)) & _uncommitted(git_root))
    if overlap:
        return False, "uncommitted changes in: " + ", ".join(overlap)
    if _uncommitted(git_wt):
        code, out, err = git_wt._run(["git", "add", "-A"])
        if code != 0:
            return False, _message(out, err) or "git add failed"
        code, out, err = git_wt._run(["git", "commit", "-m", f"agent: {session}"])
        if code != 0:
            return False, _message(out, err) or "git commit failed"
    code, out, err = git_root._run(["git", "merge", "--no-ff", wt.branch])
    if code == 0:
        return True, _message(out, err)
    code, conflicts, _ = git_root._run(
        ["git", "diff", "--name-only", "--diff-filter=U"]
    )
    git_root._run(["git", "merge", "--abort"])
    names = _lines(conflicts) if code == 0 else []
    if names:
        return False, "conflict in: " + ", ".join(names)
    return False, _message(out, err) or "merge failed"


def discard(root: Path, wt: AgentWorktree) -> tuple[bool, str]:
    git = Git(Path(root).resolve())
    code, out, err = git._run(
        ["git", "worktree", "remove", "--force", str(wt.path)]
    )
    if code != 0:
        return False, _message(out, err) or "git worktree remove failed"
    code, out, err = git._run(["git", "branch", "-D", wt.branch])
    if code != 0:
        return False, _message(out, err) or "git branch -D failed"
    return True, _message(out, err)


def _uncommitted(git: Git) -> set[str]:
    paths: set[str] = set()
    for argv in (
        ["git", "diff", "--name-only"],
        ["git", "diff", "--cached", "--name-only"],
        ["git", "ls-files", "--others", "--exclude-standard"],
    ):
        code, out, _ = git._run(argv)
        if code == 0:
            paths.update(_lines(out))
    return paths


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def _message(out: str, err: str) -> str:
    return (out + err).strip()
