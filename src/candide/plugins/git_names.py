"""Branches and tags renamed, deleted, and sent to the server. A commit that only one of them has is counted before it goes."""

from __future__ import annotations

from dataclasses import dataclass

from candide.plugins.git import _NETWORK_SECONDS, HOOK_SECONDS, Git

BRANCH, TAG = "branch", "tag"
_PREFIX = {BRANCH: "refs/heads/", TAG: "refs/tags/"}
_FACTS = "%(refname)%00%(HEAD)%00%(worktreepath)%00%(upstream)%00%(upstream:remotename)%00%(upstream:remoteref)"
_MOVED = "changed meanwhile: look again"


@dataclass(frozen=True)
class There:
    """A branch or a tag as a server has it."""

    remote: str
    ref: str  # its full name there
    sha: str

    @property
    def name(self) -> str:
        return self.ref.removeprefix(_PREFIX[BRANCH]).removeprefix(_PREFIX[TAG])

    @property
    def tracking(self) -> str:
        """Where a branch of the server is seen here."""
        return f"refs/remotes/{self.remote}/{self.name}"


@dataclass(frozen=True)
class _Local:
    current: bool
    folder: str  # where it is checked out, "" when it is not
    upstream: str
    remote: str
    there: str  # the full name, on the server, of the branch it follows


@dataclass(frozen=True)
class Going:
    """What a deletion takes away."""

    ref: str
    sha: str
    only_here: int  # commits on no other branch, no tag and no server
    last: str  # the subject of the newest of them


def main_stays(there: There) -> str:
    return f"{there.name} is the server's main branch: it stays"


def going_words(going: Going) -> str:
    if not going.only_here:
        return "No commit is lost: each is on another branch, a tag or a server."
    if going.only_here == 1:
        return f"Its commit “{going.last}” is nowhere else, here or on a server: it is lost."
    return f"{going.only_here} of its commits are nowhere else, here or on a server: they are lost. The last is “{going.last}”."


class GitNames:
    def __init__(self, git: Git):
        self._git = git

    def going(self, ref: str) -> Going:
        """`ref`: a full name, `refs/heads/fix`, `refs/remotes/origin/fix` or `refs/tags/v1`."""
        sha = self._sha(ref)
        others = [part for kind in ("heads", "remotes", "tags") for part in (*_without(ref, kind), f"--glob=refs/{kind}")]
        lone = self._read(["git", "log", "--no-show-signature", "--format=%s", ref, "--not", *others, "--"]).splitlines()
        return Going(ref, sha, len(lone), lone[0] if lone else "")

    def rename_branch(self, old: str, new: str) -> tuple[bool, str]:
        if not self._is_branch_name(new):
            return False, f"not a branch name: {new!r}"
        branch = self._branch(old)
        if branch.folder and not branch.current:
            return False, _elsewhere(old, branch.folder)
        ok, output = self._git._action(["git", "branch", "-m", old, new])
        if not ok:
            return False, output
        if branch.there != _PREFIX[BRANCH] + old:
            return True, f"{old} is now {new}"
        self._git._action(["git", "config", f"branch.{new}.merge", _PREFIX[BRANCH] + new])  # git refuses a push between two names
        return True, f"{old} is now {new}. The server still has {old}: a push sends {new}, then {old} can be deleted there"

    def delete(self, going: Going) -> tuple[bool, str]:
        """The branch or tag of this repository that `going` is about, unless it moved since."""
        kind = BRANCH if going.ref.startswith(_PREFIX[BRANCH]) else TAG
        name = going.ref.removeprefix(_PREFIX[kind])
        if self._sha(going.ref) != going.sha:
            return False, f"{name} {_MOVED}"
        if kind == BRANCH:
            branch = self._branch(name)
            if branch.current:
                return False, f"{name} is checked out: check out another branch first"
            if branch.folder:
                return False, _elsewhere(name, branch.folder)
        ok, output = self._git._action(["git", "branch", "-D", name] if kind == BRANCH else ["git", "tag", "-d", name])
        return ok, f"Deleted {name}: “…” above the changes brings it back. It was at {going.sha[:10]}" if ok else output

    def branch_there(self, name: str) -> There | None:
        """The server's branch of the same name that the branch `name` follows."""
        branch = self._branch(name)
        return self._tracked(branch.remote, branch.there, branch.upstream) if branch.there == _PREFIX[BRANCH] + name else None

    def remote_branch(self, tracking: str) -> There | None:
        """The server's branch that `refs/remotes/origin/fix` shows."""
        short = tracking.removeprefix("refs/remotes/")
        remote = max((name for name in self._remotes() if short.startswith(name + "/")), key=len, default="")
        # simplify: a server's branch is taken to have here the name it has there, as `git clone` sets it.
        return self._tracked(remote, _PREFIX[BRANCH] + short.removeprefix(remote + "/"), tracking) if remote else None

    def on_server(self, name: str) -> There | None:
        """The server's branch named `fix` or `origin/fix`, with or without one here."""
        here = self.branch_there(name) if self._git._run(["git", "rev-parse", "--verify", "-q", _PREFIX[BRANCH] + name])[0] == 0 else None
        return here or self.remote_branch(f"refs/remotes/{name}") or self.remote_branch(f"refs/remotes/{self._server()}/{name}")

    def is_main(self, there: There) -> bool:
        """The branch everybody starts from; asks the server."""
        return f"ref: {there.ref}\tHEAD" in self._read(["git", "ls-remote", "--symref", "--", there.remote, "HEAD"]).splitlines()

    def tag_there(self, name: str) -> There | None:
        """Asks the server."""
        remote, ref = self._server(), _PREFIX[TAG] + name
        sha = self._server_tags(remote).get(ref) if remote else None
        return There(remote, ref, sha) if sha else None

    def delete_there(self, there: There) -> tuple[bool, str]:
        """Unless somebody moved it since."""
        lease = f"--force-with-lease={there.ref}:{there.sha}"
        ok, output = self._git._action(["git", "push", lease, "--", there.remote, f":{there.ref}"], HOOK_SECONDS)
        if ok:
            return True, f"Deleted {there.name} on {there.remote}. It was at {there.sha[:10]}"
        now = self._git._run(["git", "ls-remote", "--", there.remote, there.ref], _NETWORK_SECONDS)
        if now[0] != 0 or now[1].startswith(there.sha):
            return False, output
        if now[1].strip():
            return False, f"{there.name} has moved on {there.remote}: fetch, and look at it first"
        if there.ref.startswith(_PREFIX[BRANCH]):
            self._git._action(["git", "update-ref", "-d", there.tracking])
        return True, f"{there.remote} has no {there.name} any more"

    def tags(self) -> list[str]:
        """The last made first."""
        refs = self._read(["git", "for-each-ref", "--sort=-creatordate", "--format=%(refname)", _PREFIX[TAG]]).split()
        return [ref.removeprefix(_PREFIX[TAG]) for ref in refs]

    def push_tag(self, name: str) -> tuple[bool, str]:
        self._sha(_PREFIX[TAG] + name)
        return self._push_tags([name])

    def new_tags(self) -> list[str]:
        """Those the server has not, the last made first; asks it."""
        if not (remote := self._server()):
            raise RuntimeError("This project has no server (git remote add)")
        there = self._server_tags(remote)
        return [name for name in self.tags() if _PREFIX[TAG] + name not in there]

    def push_tags(self, names: list[str]) -> tuple[bool, str]:
        return self._push_tags(names) if names else (True, "The server has every tag already")

    def _push_tags(self, names: list[str]) -> tuple[bool, str]:
        if not (remote := self._server()):
            return False, "This project has no server (git remote add)"
        ok, output = self._git._action(["git", "push", "--", remote, *(_PREFIX[TAG] + name for name in names)], HOOK_SECONDS)
        sent = ", ".join(names) if len(names) < 4 else f"{len(names)} tags"
        if ok:
            return True, f"Sent {sent} to {remote}"
        return False, f"{remote} has another tag of this name: it stays as it is there" if "already exists" in output else output

    def _branch(self, name: str) -> _Local:
        ref = _PREFIX[BRANCH] + name
        rows = [line.split("\0") for line in self._read(["git", "for-each-ref", f"--format={_FACTS}", ref]).splitlines()]
        found = next((_Local(head == "*", *others) for full, head, *others in rows if full == ref), None)
        if found is None:
            raise RuntimeError(f"no branch named {name!r}")
        return found

    def _tracked(self, remote: str, ref: str, tracking: str) -> There | None:
        code, sha, _ = self._git._run(["git", "rev-parse", "--verify", "-q", tracking])
        return There(remote, ref, sha.strip()) if code == 0 else None

    def _server(self) -> str:
        """The one the branch follows, else `origin`, else the first."""
        remotes = self._remotes()
        code, branch, _ = self._git._run(["git", "symbolic-ref", "-q", "HEAD"])
        follows = self._git._run(["git", "for-each-ref", "--format=%(upstream:remotename)", branch.strip()])[1].strip() if code == 0 else ""
        return next((name for name in (follows, "origin", *remotes) if name in remotes), "")

    def _server_tags(self, remote: str) -> dict[str, str]:
        code, out, err = self._git._run(["git", "ls-remote", "--tags", "--refs", "--", remote], _NETWORK_SECONDS)
        if code != 0:
            raise RuntimeError(err.strip() or f"{remote} did not answer")
        return {ref: sha for sha, _, ref in (line.partition("\t") for line in out.splitlines())}

    def _remotes(self) -> list[str]:
        return [name for name in self._git._run(["git", "remote"])[1].splitlines() if not name.startswith("-")]

    def _is_branch_name(self, name: str) -> bool:
        return not name.startswith("-") and name != "HEAD" and self._git._run(["git", "check-ref-format", _PREFIX[BRANCH] + name])[0] == 0

    def _sha(self, ref: str) -> str:
        code, out, _ = self._git._run(["git", "rev-parse", "--verify", "-q", ref]) if ref.startswith("refs/") else (1, "", "")
        if code != 0:
            raise RuntimeError(f"nothing is named {ref}")
        return out.strip()

    def _read(self, argv: list[str]) -> str:
        code, out, err = self._git._run(argv, _NETWORK_SECONDS)
        if code != 0:
            raise RuntimeError(err.strip() or f"{' '.join(argv[:2])} exited with code {code}")
        return out


def _without(ref: str, kind: str) -> list[str]:
    return [f"--exclude={ref}"] if ref.startswith(f"refs/{kind}/") else []


def _elsewhere(name: str, folder: str) -> str:
    return f"{name} is checked out in {folder}: an agent, or you, may be working there"
