"""The everyday git loop: status, fetch, pull, push, stage and commit, through the git command line."""

import functools
import os
import pathlib
import shutil
import subprocess
from collections.abc import Collection

from candide.core.changed_symbols import Hunk, parse_hunks
from candide.core.code_model import Unavailable
from candide.core.files import read_regular
from candide.core.notebook import MOST_BYTES, is_notebook
from candide.core.trust import Trust, user_settings
from candide.plugins.git_answers import plain
from candide.plugins.git_guard import guarded
from candide.plugins.git_model import Commit, GitStatus, parse_log, parse_status, within
from candide.plugins.git_patch import after, between, parse, partial, shown
from candide.plugins.notebook_diff import notebook_diff
from candide.plugins.notebook_parts import CellDiff, cell_diff

_NETWORK_SECONDS = 60.0
_SECONDS = 10.0
HOOK_SECONDS = 300.0  # what may run the user's hooks, or sign: a check of the whole project takes minutes
_LOG_FORMAT = "%H%x00%an%x00%at%x00%s"
# Candide runs status and diffs by itself, on opening a folder: a .git/config that came with the
# folder (an unpacked archive) must not run its programs through them. simplify: filter drivers
# (.gitattributes + filter.*.clean) still run; a workspace-trust prompt is the complete answer.
# log.showSignature: log and show would run gpg.program on a signed commit.
_SAFE = ("-c", "core.fsmonitor=false", "-c", "core.quotePath=false", "-c", "log.showSignature=false")
_NO_PROGRAMS = ("--no-ext-diff", "--no-textconv")
_MAX_WHOLE_FILE = 2_000_000
_AS_A_PATCH = ("--no-color", "--no-relative", "-U3", "--src-prefix=a/", "--dst-prefix=b/", "--submodule=short")
_FETCHING = ("fetch", "pull")
_OTHER_FETCH = "cannot lock ref 'refs/remotes/"  # the window's own, or one in a terminal, was faster
STAGE, UNSTAGE, DISCARD = "stage", "unstage", "discard"
_DIFF_ARGS = (*_NO_PROGRAMS, "-U0", "--no-color", "--relative")


# Which repository git works in, whatever the folder: git sets them for its hooks and editor, and Candide may be started from there.
_OF_A_REPOSITORY = frozenset(
    "GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_COMMON_DIR GIT_PREFIX GIT_NAMESPACE".split()
)


def _environment() -> dict[str, str]:
    # No credential prompts: one nobody can see would hang the command (GIT_TERMINAL_PROMPT);
    # a fixed locale keeps the messages stable.
    return {
        **{name: value for name, value in os.environ.items() if name not in _OF_A_REPOSITORY},
        "GIT_TERMINAL_PROMPT": "0",
        # Reading the status at each save must not lock the index: a commit in the user's terminal would fail.
        "GIT_OPTIONAL_LOCKS": "0",
        "GCM_INTERACTIVE": "never",
        # ":" is git's own word for no editor: one that opened here would wait for nobody.
        "GIT_EDITOR": ":",
        "GIT_SEQUENCE_EDITOR": ":",
        "LC_ALL": "C",
    }


def named(path: str) -> str:
    """The file `path` and no other: git takes a plain name that has a "*" or a "[" for a pattern. Not by the environment:
    the user's hooks would get it too."""
    return f":(literal){path}"


def inside_repository(root: pathlib.Path) -> bool:
    """Without running git, which would read the repository's own config."""
    folder = pathlib.Path(root).resolve()
    return any((path / ".git").exists() for path in (folder, *folder.parents))


class Git:
    """One repository, driven through the git command line."""

    def __init__(self, root: pathlib.Path, writes: pathlib.Path | None = None):
        """`writes`: the folder whose files it writes, when it is another one."""
        self.root = pathlib.Path(root)
        self._writes = writes or self.root

    def available(self) -> bool:
        """git is installed and `root` is inside a work tree."""
        if shutil.which("git") is None:
            return False
        code, out, _ = self._run(["git", "rev-parse", "--is-inside-work-tree"])
        return code == 0 and out.strip() == "true"

    def status(self) -> GitStatus:
        code, out, err = self._run(
            ["git", "status", "--porcelain=v2", "--branch", "-z"]
        )
        if code != 0:
            raise RuntimeError(err.strip() or f"git status exited with code {code}")
        return within(parse_status(out), self.prefix())

    def ignored(self) -> list[str]:
        """Paths git ignores, from this folder; a whole folder is one, ending in "/"."""
        code, out, _ = self._run(["git", "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory"])
        return [path for path in out.split("\0") if path] if code == 0 else []

    def ignores(self, path: str) -> bool:
        """Also when git cannot tell."""
        code, _out, _ = self._run(["git", "check-ignore", "-q", "--", path])
        return code != 1

    def incoming(self, limit: int = 200) -> list[Commit]:
        """The upstream's commits that are not here yet."""
        return self._log("HEAD..@{u}", limit)

    def outgoing(self) -> list[Commit]:
        """This branch's commits that are not on the upstream yet."""
        return self._log("@{u}..HEAD", 200)

    def diff(self, path: str, staged: bool = False) -> str:
        """The unified diff of `path`, staged or not."""
        cells = self._cells(path, *(("HEAD", path, True) if staged else ("", path)))
        return self._diff(path, staged) if cells is None else cells

    def _diff(self, path: str, staged: bool) -> str:
        return shown(self.raw_diff(path, staged))

    def raw_diff(self, path: str, staged: bool) -> bytes:
        """As git writes it, whatever the user's settings for diffs: `apply_part` takes parts of it."""
        diff = ["git", "diff", *_NO_PROGRAMS, *_AS_A_PATCH]
        if staged:
            _, out, _ = self._run_bytes([*diff, "--cached", "--", named(path)])
            return out
        if not self._in_index(path):
            # An untracked file has no git diff: show the whole file as added.
            code, out, _ = self._run_bytes([*diff, "--no-index", "--", "/dev/null", path])
            return out if code in (0, 1) else b""
        _, out, _ = self._run_bytes([*diff, "--", named(path)])
        return out

    def same_at(self, commit: str, path: str) -> bool:
        """Whether the file here is as it was at `commit`: a file git does not track, or that `commit` has not, is not."""
        if not self._in_index(path):
            return False
        if self._run(["git", "cat-file", "-e", f"{commit}:./{path}"])[0] != 0:
            return False
        return self._run(["git", "diff", "--quiet", commit, "--", named(path)])[0] == 0

    def apply_part(self, act: str, path: str, seen: bytes, chosen: Collection[int]) -> tuple[bool, str]:
        """STAGE, UNSTAGE or DISCARD the lines `chosen` of the diff the user saw, `seen` (their places in it)."""
        diff = parse(seen)
        if diff is None or self.raw_diff(path, act == UNSTAGE) != seen:
            return False, f"{path} changed meanwhile: look again"
        patch = partial(diff, os.fsencode(self.prefix() + path), chosen, undo=act != STAGE)
        return self._apply(act, patch) if patch is not None else (False, "No changed line is chosen")

    def changed_cells(self, path: str, staged: bool, seen: bytes) -> CellDiff | None:
        """What `seen`, the notebook's diff, changes, cell by cell. None when it is not in both versions, or is no notebook."""
        diff = parse(seen) if is_notebook(path) else None
        if diff is None or diff.created is not None or diff.deleted is not None:
            return None
        code, before, _ = self._run_bytes(["git", "cat-file", "blob", f"{'HEAD' if staged else ''}:./{path}"])
        if code != 0 or not before.strip() or len(before) > MOST_BYTES:
            return None
        try:
            return cell_diff(before.decode(), after(before, diff).decode())
        except (ValueError, RecursionError):
            return None

    def apply_cell(self, act: str, path: str, seen: bytes, cells: CellDiff, at: int) -> tuple[bool, str]:
        """STAGE, UNSTAGE or DISCARD one of the changes `cells` tells, of the diff the user saw, `seen`."""
        if self.raw_diff(path, act == UNSTAGE) != seen:
            return False, f"{path} changed meanwhile: look again"
        texts = cells.with_one(at) if act == STAGE else cells.without_one(at)
        patch = between(os.fsencode(self.prefix() + path), *(text.encode() for text in texts))
        return self._apply(act, patch) if patch is not None else (False, "Nothing changes")

    def _apply(self, act: str, patch: bytes) -> tuple[bool, str]:
        where = [] if act == DISCARD else ["--cached"]
        code, _, err = self._run_bytes(["git", "apply", *where, "--whitespace=nowarn", "-"], given=patch)
        return code == 0, err.decode("utf-8", "replace")

    def diff_renamed(self, old: str, new: str) -> str:
        """What changed in `new` since git was told of it as `old`."""
        if self._in_index(new) or not self._in_index(old):
            return self.diff(new)
        if (cells := self._cells(new, "", old)) is not None:
            return cells
        _, out, _ = self._run(["git", "diff", *_NO_PROGRAMS, f":./{old}", "--", new])
        return out

    def _cells(self, path: str, revision: str, old: str, staged: bool = False) -> str | None:
        """What changed in a notebook since `revision` ("": the index), where its name was `old`; None for another file."""
        if not is_notebook(path):
            return None
        return notebook_diff(path, self.text_at(revision, old), self.text_at("", path) if staged else self.file_text(path))

    def file_text(self, path: str) -> str | None:
        """As it is on the disk; None when it is no text."""
        try:
            return read_regular(self.root / path, MOST_BYTES, allow_symlink=False).decode()
        except (OSError, ValueError):
            return None

    def changed_ranges(self, ref: str = "") -> list[Hunk]:
        """The changed blocks of the work tree against HEAD, new files whole, or of the commit `ref`."""
        if ref.startswith("-"):
            raise ValueError(f"not a revision: {ref!r}")
        if ".." in ref:
            raise ValueError(f"a revision range is not supported, give one commit: {ref!r}")
        if ref:
            return self._hunks(
                ["git", "show", *_DIFF_ARGS, "--format=", "--end-of-options", ref, "--"]
            )
        tracked = self._hunks(["git", "diff", *_DIFF_ARGS, self._base(), "--"])
        return tracked + [
            hunk for path in self.untracked() if (hunk := self._whole_file(path))
        ]

    def show(self, sha: str) -> str:
        """The diff of the commit `sha`."""
        _, out, _ = self._run(["git", "show", *_NO_PROGRAMS, "--format=", sha])
        return out

    def head_text(self, path: str) -> str | None:
        """The file at HEAD, or None when it is not there (new file, or no commit yet)."""
        return self.text_at("HEAD", path)

    def text_at(self, revision: str, path: str) -> str | None:
        """The file at `revision`, or None when it is not there."""
        code, out, _ = self._run(
            ["git", "show", "--end-of-options", f"{revision}:./{path}"]
        )  # ./: from the workspace
        return None if code != 0 else out

    def has_commit(self, sha: str) -> bool:
        return self._run(["git", "cat-file", "-e", f"{sha}^{{commit}}"])[0] == 0

    def tracked_remote(self) -> str:
        """The remote this branch follows; "" for none."""
        code, out, _ = self._run(["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"])
        return out.partition("/")[0] if code == 0 else ""

    def last_pushed(self, remote: str) -> str | None:
        """HEAD, or the last commit before it that `remote` had when last asked."""
        code, out, _ = self._run(["git", "rev-list", "--first-parent", "HEAD", "--not", f"--remotes={remote}"])
        if code != 0:
            return None
        ours = out.split()
        code, out, _ = self._run(["git", "rev-parse", "--verify", "-q", f"{ours[-1]}^" if ours else "HEAD"])
        return out.strip() if code == 0 else None

    def fetch(self) -> tuple[bool, str]:
        # Without FETCH_HEAD: a pull in a terminal, or of the user here, would read this one's in place of its own and merge nothing.
        ok, output = self._action(["git", "fetch", "--no-write-fetch-head"], _NETWORK_SECONDS)
        if not ok and "unknown option" in output:  # git before 2.29
            return self._action(["git", "fetch"], _NETWORK_SECONDS)
        return ok, output

    def push(self, remote: str | None = None) -> tuple[bool, str]:
        where = []
        if not self.status().upstream:
            name = remote or "origin"
            if name.startswith("-") or name not in self._run(["git", "remote"])[1].splitlines():
                return False, f"This project has no server named {name!r} (git remote add)"
            where = ["-u", "--", name, "HEAD"]
        return self.action(["git", "push", *where])

    def stage(self, path: str) -> tuple[bool, str]:
        return self._action(["git", "add", "--", named(path)])

    def unstage(self, path: str) -> tuple[bool, str]:
        return self._action(["git", "restore", "--staged", "--", named(path)])

    def discard(self, path: str) -> tuple[bool, str]:
        """Revert the file to its committed contents; a new file or folder is deleted."""
        if not self._in_index(path):
            return self._action(["git", "clean", "-f", "-d", "--", named(path)])
        return self._action(["git", "restore", "--worktree", "--", named(path)])

    def stage_all(self) -> tuple[bool, str]:
        return self._action(["git", "add", "-A"])

    def unstage_all(self) -> tuple[bool, str]:
        # reset, not restore --staged: it also works before the first commit
        return self._action(["git", "reset", "-q"])

    def commit(self, message: str) -> tuple[bool, str]:
        return self._action(["git", "commit", "-m", message], HOOK_SECONDS)

    def action(self, argv: list[str]) -> tuple[bool, str]:
        """What may run the user's hooks; a failure's text as the window says it."""
        ok, output = self._action(argv, HOOK_SECONDS)
        return ok, output if ok else plain(output)

    def count(self, *what: str) -> int:
        """How many commits `git rev-list --count` counts of `what`; 0 when git cannot tell."""
        code, out, _ = self._run(["git", "rev-list", "--count", *what])
        return int(out) if code == 0 else 0

    def _log(self, revision_range: str, limit: int) -> list[Commit]:
        code, out, _ = self._run(
            [
                "git",
                "log",
                "-z",
                f"--format={_LOG_FORMAT}",
                f"-n{limit}",
                revision_range,
            ]
        )
        if code != 0:
            return []  # no upstream, or no commits yet
        return parse_log(out)

    def elsewhere(self, *what: str) -> list[str]:
        """The files that `git diff what` names outside of this folder, when it is only a part of the repository: the
        local history does not have them."""
        if not (prefix := self.prefix()):
            return []
        _, out, _ = self._run(["git", "diff", "--no-relative", "--no-renames", "--name-only", "-z", *what])
        return [path for path in out.split("\0") if path and not path.startswith(prefix)]

    def prefix(self) -> str:
        """Where the workspace sits in the repository: "" at its top, else "sub/"."""
        code, out, _ = self._run(["git", "rev-parse", "--show-prefix"])
        return out.strip() if code == 0 else ""

    def _base(self) -> str:
        """HEAD, or the empty tree before the first commit."""
        code, _, _ = self._run(["git", "rev-parse", "--verify", "-q", "HEAD"])
        if code == 0:
            return "HEAD"
        _, out, _ = self._run(["git", "hash-object", "-t", "tree", "/dev/null"])
        return out.strip()

    def _hunks(self, argv: list[str]) -> list[Hunk]:
        code, out, err = self._run(argv)
        if code != 0:
            raise Unavailable(err.strip() or "git failed")
        return parse_hunks(out)

    def untracked(self) -> list[str]:
        _, out, _ = self._run(
            ["git", "ls-files", "-z", "--others", "--exclude-standard"]
        )
        return [path for path in out.split("\0") if path]

    def _whole_file(self, path: str) -> Hunk | None:
        file = self.root / path
        try:
            if file.is_symlink() or file.stat().st_size > _MAX_WHOLE_FILE:
                return None
            lines = len(file.read_text(encoding="utf-8").splitlines())
        except (OSError, UnicodeDecodeError):
            return None
        return Hunk(path, 0, lines, 0, 0) if lines else None

    def _in_index(self, path: str) -> bool:
        code, out, _ = self._run(["git", "ls-files", "--", named(path)])
        return code == 0 and out.strip() != ""

    def _action(self, argv: list[str], timeout: float = _SECONDS) -> tuple[bool, str]:
        code, out, err = self._run(argv, timeout)
        if code != 0 and argv[1] in _FETCHING and _OTHER_FETCH in err:  # it has brought nothing yet: again, after the other
            code, out, err = self._run(argv, timeout)
        return code == 0, out + err

    def _run(
        self, argv: list[str], timeout: float = _SECONDS, environment: dict[str, str] | None = None
    ) -> tuple[int, str, str]:
        """`environment` is added to the usual one."""
        try:
            result = self._subprocess(
                argv, timeout, environment, text=True, encoding="utf-8", errors="replace"
            )
        except subprocess.TimeoutExpired:
            return -1, "", "timed out"
        return result.returncode, result.stdout, result.stderr

    def _run_bytes(
        self, argv: list[str], timeout: float = _SECONDS, given: bytes | None = None
    ) -> tuple[int, bytes, bytes]:
        """The same, with output as git wrote it: file contents and `-z` names stay exact.
        `given` is what git reads."""
        reads = {} if given is None else {"input": given}
        try:
            result = self._subprocess(argv, timeout, **reads)
        except subprocess.TimeoutExpired:
            return -1, b"", b"timed out"
        return result.returncode, result.stdout, result.stderr

    def start(self, argv: list[str]) -> subprocess.Popen:
        """One that may be ended before it is done; it reads what it is given, and says no error."""
        return subprocess.Popen(
            [argv[0], *_SAFE, *argv[1:]],
            cwd=self.root,
            env=guarded(_environment(), self._writes, self.root),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )

    def _subprocess(self, argv: list[str], timeout: float, environment: dict[str, str] | None = None, **more):
        return subprocess.run(
            [argv[0], *_SAFE, *argv[1:]],
            check=False,
            cwd=self.root,
            env={**guarded(_environment(), self._writes, self.root), **(environment or {})},
            capture_output=True,
            timeout=timeout,
            **more,
        )


class GitPlugin:
    """The git commands, registered for the palette, the console and the agents."""

    def __init__(self, core, git: Git):
        self._git = git
        # Staging asks nothing: nothing leaves the user's files, and a click undoes it. What is committed is asked.
        for name, function, mutating in (
            ("git.status", self.status, False),
            ("git.fetch", self.fetch, True),
            ("git.push", self.push, True),
            ("git.stage", self.stage, False),
            ("git.unstage", self.unstage, False),
            ("git.stage_all", self.stage_all, False),
            ("git.unstage_all", self.unstage_all, False),
            ("git.discard", self.discard, True),
        ):
            core.commands.command(name, mutating=mutating)(function)

    def stop(self) -> None:
        pass

    def status(self) -> GitStatus:
        """The branch, upstream, ahead/behind and the changed files."""
        return self._git.status()

    def fetch(self) -> tuple[bool, str]:
        """Download the upstream's new commits."""
        return self._git.fetch()

    def push(self, remote: str | None = None) -> tuple[bool, str]:
        """Push the branch; without an upstream, set it on `remote` (default origin)."""
        return self._git.push(remote)

    def stage(self, path: str) -> tuple[bool, str]:
        """Stage the file. To commit it, git.commit takes its path: no need to stage it first."""
        return self._git.stage(path)

    def unstage(self, path: str) -> tuple[bool, str]:
        """Unstage the file, leaving the work tree alone."""
        return self._git.unstage(path)

    def stage_all(self) -> tuple[bool, str]:
        """Stage every change and new file."""
        return self._git.stage_all()

    def unstage_all(self) -> tuple[bool, str]:
        """Unstage every change, leaving the work tree alone."""
        return self._git.unstage_all()

    def discard(self, path: str) -> tuple[bool, str]:
        """Revert the file's changes; a new file is deleted."""
        return self._git.discard(path)


def _review_of(core, session_id: int) -> str:
    """The review an agent was started for, "" for another agent."""
    try:
        return getattr(core.agents.get(session_id).purpose, "key", "")
    except (AttributeError, KeyError):
        return ""


def _reviews_in_use(core) -> set[str]:
    sessions = core.agents.running() if core.agents is not None else ()
    return {getattr(each.purpose, "key", "") for each in sessions if not each.ended}


def activate(core):
    # simplify: a folder trusted after opening gets these commands at the next start.
    root = core.workspace.root
    if not inside_repository(root) or not Trust().trusts(root):
        return None
    git = Git(root)
    if not git.available():
        return None
    from candide.plugins.change_review import ChangeReview, add_commands  # they run git through this module
    from candide.plugins.git_committing import Committing
    from candide.plugins.git_facts import GitFacts
    from candide.plugins.git_log import GitLog, GitLogCommands
    from candide.plugins.git_tools import GitTools
    from candide.plugins.interface_changes import InterfaceCommands
    from candide.plugins.github_tools import add_tools

    add_tools(core)
    GitTools(core, git)
    Committing(core, git)
    InterfaceCommands(core, git)
    GitLogCommands(core, GitLog(git))
    GitFacts(core, git)
    core.change_review = ChangeReview(user_settings() / "review_talks", functools.partial(_review_of, core), functools.partial(_reviews_in_use, core))
    add_commands(core.commands, core.change_review)
    return GitPlugin(core, git).stop
