"""An agent's worktree on another machine, and its mirror here: an ordinary worktree of this repository, which the review,
the merge and the rest read (docs/superpowers/specs/2026-12-25-agents-over-ssh-design.md). `bring` makes the mirror as the
agent's files are; `change` sends back what was changed in it."""

from __future__ import annotations

import collections
import contextlib
import os
import re
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from candide.agents import worktree
from candide.agents.worktree import AgentWorktree
from candide.core import ssh
from candide.core.agents import AgentSpec
from candide.core.ssh import SshError
from candide.plugins import git_guard
from candide.plugins.git import Git

_SECONDS = 120.0
_COMMITS_COMPARED = 5000
_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_HOST_KEY, _FOLDER_KEY = "candidehost", "candidefolder"


# Git without the programs its configuration names: the agent may have written them, and nobody was asked whether they may run.
# Every filter there is, is set to nothing. As options: a git of before 2.31 reads none from the environment.
_GUARD = (
    r"""git() { ( nl=$(printf '\nx'); IFS=${nl%x}; set -f; """
    r"""for key in $(command git config --name-only --get-regexp '^filter\.'); do """
    r"""case $key in *=*) echo 'a git filter has a name with = in it, and cannot be turned off' >&2; exit 1 ;; esac; """
    r"""set -- -c "$key=" "$@"; done; """
    r"""exec git -c core.hooksPath=/dev/null -c core.fsmonitor=false "$@" ); }"""
)


def _script(*lines: str) -> str:
    """On one line: some shells take no quoted text of several."""
    return "; ".join([_GUARD, *lines])


# $1: the folder. Reads commits of the project here, one a line.
_FIND = _script(
    "set -e",
    'case $1 in "~") cd ;; "~/"*) cd "$HOME/${1#"~/"}" ;; *) cd "$1" ;; esac',
    "top=$(git rev-parse --show-toplevel)",
    "if git cat-file --batch-check='%(objecttype)' | grep '^commit$' >/dev/null; then printf '%s\\n' \"$top\"; "
    "else echo 'that repository has no commit in common with this project' >&2; exit 1; fi",
)
# $1: the repository. $2: the copy's name.
_ADD = _script(
    "set -e",
    'cd "$1"',
    "mkdir -p .candide/worktrees",
    "[ -e .candide/.gitignore ] || echo '*' > .candide/.gitignore",
    'git worktree add ".candide/worktrees/$2" "agent/$2" >&2',
)
_REMOVE = _script(
    'cd "$1" || exit 1',
    'if [ -e ".candide/worktrees/$2" ]; then git worktree remove --force --force ".candide/worktrees/$2" || exit 1; fi',
    'git update-ref -d "refs/candide/$2"',
    'git branch -D "agent/$2" >&2',
)
# -p: git takes a file changed in the second the index was written for an unchanged one when the index looks newer.
# $1: the worktree. $2: the ref to keep its files in. Prints its commit and that of its files; the same files give the same one.
_TAKE = (
    "set -e",
    'cd "$1"',
    "index=$(git rev-parse --git-path index)",
    "trap 'rm -f \"$index.candide\"' EXIT",
    'cp -p "$index" "$index.candide"',
    'export GIT_INDEX_FILE="$index.candide" GIT_AUTHOR_NAME=candide GIT_AUTHOR_EMAIL=candide GIT_AUTHOR_DATE="@0 +0000" '
    'GIT_COMMITTER_NAME=candide GIT_COMMITTER_EMAIL=candide GIT_COMMITTER_DATE="@0 +0000"',
    "git add -A >&2",
    'files=$(git commit-tree "$(git write-tree)" -p HEAD -m files)',
    'git update-ref "$2" "$files"',
    'git rev-parse HEAD "$files"',
)
_SNAPSHOT = _script(*_TAKE)
# As the snapshot, after the patch it reads was put on the files.
_APPLY = _script(
    'cd "$1" || exit 1',
    'git apply --whitespace=nowarn - >&2 || { echo "the agent changed these lines since" >&2; exit 1; }',
    *_TAKE,
)
# As the snapshot, after the branch took the commit in $3, which is on the one it is at, $4.
_ADOPT = _script(
    'cd "$1" && test "$(git rev-parse HEAD)" = "$4" && git reset -q "$3" || exit 1',
    *_TAKE,
)
# PATH without the relative folders and those in the repository, $1.
_TRUSTED_PATH = (
    'top=$(cd "$1" && pwd -P) || exit 1; kept=; IFS=:; set -f; '
    'for each in $PATH; do case $each in /*) real=$(cd "$each" 2>/dev/null && pwd -P) || continue; '
    'case $real/ in "$top"/*) ;; *) kept="$kept:$each" ;; esac ;; esac; done; unset IFS; set +f; export PATH="${kept#:}"'
)
# $1: the repository. $2: the agent's folder in it. $3: the program. $4: the npm package that has it, or nothing. Then the
# program's arguments. It is looked for from /, and npx runs there: a .npmrc or a node_modules of the project says nothing.
_AGENT = _script(
    "cd /",
    "folder=$2",
    "program=$3",
    "package=$4",
    "theirs=$(\"${SHELL:-sh}\" -lc 'printf \"\\n%s\" \"$PATH\"' </dev/null 2>/dev/null | tail -n 1)",
    'export PATH="$PATH:$theirs:$HOME/.local/bin:$HOME/bin:$HOME/.npm-packages/bin:$HOME/.npm-global/bin:$HOME/.opencode/bin:/usr/local/bin:/opt/homebrew/bin"',
    _TRUSTED_PATH,
    "shift 4",
    'if found=$(command -v "$program"); then cd "$folder" && exec "$found" "$@"; exit 1; fi',
    'if [ -n "$package" ] && command -v npx >/dev/null; then exec npx --yes --package="$package" -- "$program" "$@"; fi',
    'echo "$program is not installed there${package:+, nor is npx, which would run it}" >&2',
    "exit 127",
)


@dataclass(frozen=True)
class Copy:
    """Where the agent works."""

    host: str
    folder: str  # <repository>/.candide/worktrees/<name>

    @property
    def name(self) -> str:
        return PurePosixPath(self.folder).name

    @property
    def repository(self) -> str:
        return str(PurePosixPath(self.folder).parents[2])

    @property
    def ref(self) -> str:
        return f"refs/candide/{self.name}"

    @property
    def url(self) -> str:
        return f"{self.host}:{self.repository}"


def parse(place: str) -> tuple[str, str]:
    """`box:~/prog/project` as the user writes it."""
    host, colon, folder = place.strip().partition(":")
    if not colon:
        raise ValueError("write the machine and the folder, as in box:~/prog/project")
    return ssh.checked_host(host), ssh.checked_folder(folder.rstrip("/") or "/")


def create(root: Path, agent: str, host: str, folder: str) -> AgentWorktree:
    """A worktree of the clone in `folder` there, at this project's last commit, and its mirror here."""
    host, folder = ssh.checked_host(host), ssh.checked_folder(folder)
    program = ssh.program([root])
    repository = _repository(program, root, host, folder)
    wt = worktree.create(root, f"{agent}-{_word(host)}", elsewhere=True)
    copy = Copy(host, str(PurePosixPath(repository) / ".candide" / "worktrees" / f"{wt.name}-{secrets.token_hex(3)}"))
    try:
        _push(program, root, copy, f"{wt.branch}:refs/heads/agent/{copy.name}")
        ssh.run(program, host, _ADD, repository, copy.name)
        _follow(program, wt, copy, _SNAPSHOT)
        _remember(root, wt, copy)
    except BaseException:
        _discard_mirror(root, wt)
        with contextlib.suppress(SshError):
            _remove(program, copy)
        raise
    return wt


def note(wt: AgentWorktree) -> str:
    """What the user should know of its files; "" for nothing."""
    files = _git(wt.path, ["git", "ls-files", "-z"]).split("\0")
    return git_guard.note(dict(os.environ), wt.path, filter(None, files))


def of(root: Path, wt: AgentWorktree) -> Copy | None:
    """The copy `wt` is the mirror of; None for a worktree whose agent works here."""
    host, folder = (_kept(root, wt, key) for key in (_HOST_KEY, _FOLDER_KEY))
    if not host or not folder:
        return None
    return Copy(ssh.checked_host(host), ssh.checked_folder(folder))


def bring(root: Path, wt: AgentWorktree) -> None:
    """Makes the mirror as the agent's files are now. Nothing for a worktree whose agent works here; SshError when they
    cannot be read: the mirror stays as it was."""
    copy = of(root, wt)
    if copy is not None:
        with _LOCKS[wt.path]:
            _bring(ssh.program([root]), wt, copy)


def change(root: Path, wt: AgentWorktree, act: Callable[[], tuple[bool, str]]) -> tuple[bool, str]:
    """Does `act`, which changes files of the worktree, and the same to the agent's. Undone when that is refused."""
    copy = of(root, wt)
    if copy is None:
        return act()
    with _LOCKS[wt.path]:
        done, message = act()
        return _send(ssh.program([root]), wt, copy) if done else (done, message)


def discard(root: Path, wt: AgentWorktree) -> tuple[bool, str]:
    """The worktree, and the copy it is the mirror of."""
    copy = of(root, wt)
    done, message = worktree.discard(root, wt) if copy is None else _discard_mirror(root, wt)
    if copy is None or not done:
        return done, message
    try:
        _remove(ssh.program([root]), copy)
    except SshError as error:
        return True, f"{message}\nIts copy stays in {copy.host}:{copy.folder} ({error})"
    return done, message


class Machine:
    """Where an AgentSession runs its agent."""

    def __init__(self, root: Path, wt: AgentWorktree, copy: Copy):
        self._root, self._mirror, self._copy = root, wt.path.resolve(), copy
        inner = worktree.working_path(root, wt).relative_to(wt.path)
        self.folder = str(PurePosixPath(copy.folder) / inner.as_posix())

    @property
    def host(self) -> str:
        return self._copy.host

    def command(self, spec: AgentSpec) -> list[str]:
        program, *arguments = spec.command[1:] if spec.command[0] == "{npm-bin}" else spec.command
        return ssh.argv(ssh.program([self._root]), self.host, _AGENT, self._copy.repository, self.folder, program, spec.npm, *arguments)

    def uri(self, path: Path) -> str:
        """Of the file whose place here is `path`: in the mirror, or in the project."""
        for top in (self._mirror, self._root.resolve()):
            if path.is_relative_to(top):
                start = self._copy.folder if top == self._mirror else self.folder
                return "file://" + quote(str(PurePosixPath(start) / path.relative_to(top).as_posix()))
        return "file://" + quote(path.as_posix())

    def here(self, path: str) -> str:
        """The mirror's file for one the agent names."""
        theirs = PurePosixPath(path)
        if ".." in theirs.parts or not theirs.is_relative_to(self._copy.folder):
            return path
        return str(self._mirror / theirs.relative_to(self._copy.folder))

    def ended(self, code: int, said: list[str], was_there: bool) -> str:
        """Why the agent's process ended."""
        if code == ssh.LOST and was_there:
            return f"The connection to {self.host} was lost: \u22ef > Continue takes the conversation up again"
        return ssh.reason(self.host, code, said)


_LOCKS: collections.defaultdict[Path, threading.RLock] = collections.defaultdict(threading.RLock)


def _word(host: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", host.rpartition("@")[2]).strip("-") or "remote"


def _repository(program: str, root: Path, host: str, folder: str) -> str:
    commits = _git(root, ["git", "rev-list", f"--max-count={_COMMITS_COMPARED}", "HEAD"])
    lines = ssh.run(program, host, _FIND, folder, given=commits.encode()).splitlines()
    try:
        return ssh.checked_folder(lines[-1] if lines else "")
    except ValueError as error:
        raise SshError(f"on {host}: {error}") from None


def _bring(program: str, wt: AgentWorktree, copy: Copy) -> None:
    """The commit a merge or a pull request made here goes to the agent's branch first, unless it moved on."""
    branch = f"refs/heads/{wt.branch}"
    theirs, ours = _agents_commit(wt), _git(wt.path, ["git", "rev-parse", branch]).strip()
    if theirs is None or ours == theirs:
        _follow(program, wt, copy, _SNAPSHOT)
        return
    _push(program, wt.path, copy, f"+{branch}:{copy.ref}")
    try:
        _follow(program, wt, copy, _ADOPT, ours, theirs)
    except SshError:
        _follow(program, wt, copy, _SNAPSHOT)


def _agents_commit(wt: AgentWorktree) -> str | None:
    """Where the agent's branch was when its files were last brought."""
    code, out, _ = Git(wt.path)._run(["git", "rev-parse", "--verify", "--quiet", f"{_ref(wt)}^"])
    return out.strip() if code == 0 else None


def _ref(wt: AgentWorktree) -> str:
    """The agent's files, as last brought."""
    return f"refs/candide/{wt.name}"


def _follow(program: str, wt: AgentWorktree, copy: Copy, script: str, *more: str, given: bytes = b"") -> None:
    """Runs a script that ends with a snapshot, and shows it in the mirror."""
    said = ssh.run(program, copy.host, script, copy.folder, copy.ref, *more, given=given).split()
    if len(said) != 2 or not all(map(_SHA.fullmatch, said)):
        raise SshError(f"on {copy.host}: git gave an answer that is not understood")
    head, files = said
    _git(
        wt.path,
        ["git", "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules", copy.url, f"+{copy.ref}:{_ref(wt)}"],
        ssh.for_git(program),
    )
    if _git(wt.path, ["git", "rev-parse", _ref(wt)]).strip() != files:
        raise SshError(f"the agent's files on {copy.host} changed while they were read: try again")
    _show(wt)
    _git(wt.path, ["git", "update-ref", f"refs/heads/{wt.branch}", head])


def _show(wt: AgentWorktree) -> None:
    """The mirror's files as last brought, whatever they are now."""
    _git(wt.path, ["git", "read-tree", "--reset", "-u", _ref(wt)])


def _send(program: str, wt: AgentWorktree, copy: Copy) -> tuple[bool, str]:
    try:
        _git(wt.path, ["git", "add", "-A"])
        patch = _patch(wt)
        if patch:
            _follow(program, wt, copy, _APPLY, given=patch)
    except SshError as error:
        _show(wt)
        return False, str(error)
    return True, ""


def _patch(wt: AgentWorktree) -> bytes:
    options = ["--cached", "--binary", "--full-index", "--no-renames", "--no-color", "--no-ext-diff", "--no-textconv"]
    code, patch, error = Git(wt.path)._run_bytes(["git", "diff", *options, "--src-prefix=a/", "--dst-prefix=b/", _ref(wt)], _SECONDS)
    if code != 0:
        raise SshError(error.decode("utf-8", "replace").strip() or "git diff failed")
    return patch


def _push(program: str, folder: Path, copy: Copy, what: str) -> None:
    """Without the user's own pre-push checks: they are for what they publish."""
    _git(folder, ["git", "push", "--quiet", "--no-verify", copy.url, what], ssh.for_git(program))


def _discard_mirror(root: Path, wt: AgentWorktree) -> tuple[bool, str]:
    Git(root, writes=wt.path)._run(["git", "update-ref", "-d", _ref(wt)])
    return worktree.discard(root, wt)


def _remove(program: str, copy: Copy) -> None:
    ssh.run(program, copy.host, _REMOVE, copy.repository, copy.name)


def _remember(root: Path, wt: AgentWorktree, copy: Copy) -> None:
    for key, value in ((_HOST_KEY, copy.host), (_FOLDER_KEY, copy.folder)):
        _git(root, ["git", "config", "--local", f"branch.{wt.branch}.{key}", value])


def _kept(root: Path, wt: AgentWorktree, key: str) -> str:
    code, out, _ = Git(root)._run(["git", "config", "--local", "--get", f"branch.{wt.branch}.{key}"])
    return out.removesuffix("\n") if code == 0 else ""


def _git(folder: Path, argv: list[str], environment: dict[str, str] | None = None) -> str:
    code, out, err = Git(folder)._run(argv, _SECONDS, environment)
    if code != 0:
        raise SshError(_reason(err or out) or f"git {argv[1]} failed")
    return out


def _reason(said: str) -> str:
    """Git's own word for it: what follows is advice."""
    first = next((line for line in said.splitlines() if line.startswith(("fatal:", "error:"))), said)
    return ssh.last_line(first)
