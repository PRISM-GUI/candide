import hashlib
import itertools
import os
import threading
import uuid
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


BASES = "refs/candide/base/"  # by worktree name: where a worktree's work began, when not where its branch meets HEAD
_CARRYING = threading.Lock()  # one at a time: agents given the same work have git write the same objects, which Windows refuses to two at once
_REF_LETTERS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._/-@^~")


@dataclass(frozen=True)
class Start:
    """Where a new worktree begins: a commit, and the uncommitted work it is given on top of it, as a commit of its own
    that no branch holds. `said` tells what it started from, for the agent and the user."""

    commit: str = "HEAD"
    carried: str = ""
    said: str = "from the project's branch"
    files: tuple[str, ...] = ()  # those of `carried`


def start_at_ref(root: Path, ref: str) -> Start:
    """A branch, tag or commit of the project's repository."""
    if not ref or len(ref) > 200 or ref.startswith("-") or not set(ref) <= _REF_LETTERS:
        raise ValueError(f"{ref!r} is not a git ref: a branch, a tag or a commit")
    code, out, _ = Git(Path(root).resolve())._run(["git", "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}"])
    if code != 0 or not out.strip():
        raise ValueError(f"no branch, tag or commit {ref!r} in this project's repository")
    return Start(out.strip(), said=f"from {ref} ({out.strip()[:7]})")


def start_at_work(path: Path) -> Start:
    """Where the worktree at `path` is: its HEAD, and what is not committed there, untracked files too, written as a
    commit object that no branch, index or stash holds, so that its own files and index stay as they are."""
    git = Git(Path(path))
    code, head, err = git._run(["git", "rev-parse", "--verify", "HEAD^{commit}"])
    if code != 0:
        raise RuntimeError(_message(head, err) or "the leader's worktree has no commit")
    head = head.strip()
    files = sorted(_uncommitted(git))
    if not files:
        return Start(head, said=f"from the leader's work ({head[:7]})")
    with _CARRYING:
        carried = _written(git, head)
    return Start(head, carried, f"from the leader's work ({head[:7]}) and its uncommitted changes", tuple(files))


def _written(git: Git, head: str) -> str:
    """The commit object of what is not committed, on top of `head`."""
    code, folder, err = git._run(["git", "rev-parse", "--absolute-git-dir"])
    if code != 0:
        raise RuntimeError(_message(folder, err) or "the leader's worktree has no git folder")
    index = Path(folder.strip()) / f"candide-carried-index-{uuid.uuid4().hex}"  # its own: the leader's index stays as it is, two may start at once
    try:
        own = {"GIT_INDEX_FILE": str(index)}
        for argv in (["git", "read-tree", head], ["git", "add", "-A", "--", ":/"]):
            code, out, err = git._run(argv, environment=own)
            if code != 0:
                raise RuntimeError(_message(out, err) or "the leader's changes could not be read")
        code, tree, err = git._run(["git", "write-tree"], environment=own)
        if code != 0:
            raise RuntimeError(_message(tree, err) or "the leader's changes could not be read")
    finally:
        index.unlink(missing_ok=True)
    code, carried, err = git._run(["git", "commit-tree", tree.strip(), "-p", head, "-m", "the leader's uncommitted work"])
    if code != 0:
        raise RuntimeError(_message(carried, err) or "the leader's changes could not be read")
    return carried.strip()


def base_of(root: Path, wt: AgentWorktree) -> str:
    """Where its work began: the commit it was started from, with what it was given; else where its branch meets HEAD."""
    git = Git(Path(root).resolve())
    code, out, _ = git._run(["git", "rev-parse", "--verify", "--quiet", f"{BASES}{wt.name}^{{commit}}"])
    if code == 0 and out.strip():
        return out.strip()
    code, out, _ = git._run(["git", "merge-base", "HEAD", wt.branch])
    return out.strip() if code == 0 else ""


def commits(root: Path, wt: AgentWorktree) -> list[tuple[str, str, int]]:
    """What the agent committed on its branch since its base, the newest first: (sha, subject, time)."""
    base = base_of(root, wt)
    if not base:
        return []
    code, out, _ = Git(Path(root).resolve())._run(["git", "log", "-z", "--format=%H%x1f%ct%x1f%s", f"{base}..{wt.branch}", "--"])
    if code != 0:
        return []
    found = [record.split("\x1f", 2) for record in out.split("\0") if record.strip()]
    return [(sha.strip(), subject, int(when)) for sha, when, subject in found]


def create(root: Path, agent: str, elsewhere: bool = False, start: Start = Start()) -> AgentWorktree:
    """`elsewhere`: its files will be those of another machine, whose programs git must not run. `start`: where it
    begins; anywhere but the project's HEAD, it is kept as its base."""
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
        ["git", "worktree", "add", "-b", branch, str(path), start.commit]
    )
    if code != 0:
        git_guard.unmark(path)
        raise RuntimeError(_message(out, err) or "git worktree add failed")
    wt = AgentWorktree(name, path, branch)
    if start.commit != "HEAD":
        try:
            _begin_at(root, wt, start)
        except RuntimeError:
            discard(root, wt)
            raise
    return wt


def _begin_at(root: Path, wt: AgentWorktree, start: Start) -> None:
    """The work it was given, in its files and staged, not committed, and its base kept: staged, a new file of the
    leader's is not one of its own."""
    if start.carried:
        code, out, err = Git(wt.path)._run(["git", "read-tree", "-m", "-u", start.commit, start.carried])
        if code != 0:
            raise RuntimeError(_message(out, err) or "the leader's changes could not be given")
    code, out, err = Git(root)._run(["git", "update-ref", f"{BASES}{wt.name}", start.carried or start.commit])
    if code != 0:
        raise RuntimeError(_message(out, err) or "its base could not be kept")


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
    if _kept_base(git_root, wt) and wt.path.is_dir():
        return _changed_since(Git(wt.path), base_of(root, wt))
    base = base_of(root, wt)
    if base:
        code, out, _ = git_root._run(
            ["git", "diff", "--name-only", "-z", "--no-renames", base, wt.branch]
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
        _merged_base(git_root, wt)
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


def _kept_base(git: Git, wt: AgentWorktree) -> bool:
    return git._run(["git", "rev-parse", "--verify", "--quiet", f"{BASES}{wt.name}"])[0] == 0


def _changed_since(git: Git, base: str) -> list[str]:
    """Its files that differ from `base`, committed or not, and those git does not know yet."""
    code, out, _ = git._run(["git", "diff", "--name-only", "-z", "--no-renames", base])
    tracked = _paths(out) if code == 0 else []
    code, out, _ = git._run(["git", "ls-files", "--others", "--exclude-standard", "-z"])
    return sorted({*tracked, *(_paths(out) if code == 0 else [])})


def _merged_base(git: Git, wt: AgentWorktree) -> None:
    """What was merged is no longer its work: a kept base moves to its branch, as where it meets HEAD would."""
    if _kept_base(git, wt):
        git._run(["git", "update-ref", f"{BASES}{wt.name}", wt.branch])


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
    git._run(["git", "update-ref", "-d", f"{BASES}{wt.name}"])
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
