"""What the interface of the project's library became since a release: the headers and Python modules of a tag against those of today."""

from __future__ import annotations

import os
import re
import urllib.parse
from collections import Counter
from collections.abc import Iterable

from candide.core.cpp_declarations import HEADERS, cpp_declarations
from candide.core.files import read_regular
from candide.core.interface import GONE, Change, Declared, compare
from candide.core.python_declarations import python_declarations
from candide.core.test_partners import in_tests
from candide.core.workspace import is_vendored
from candide.plugins.changed_files import _blobs, _sizes
from candide.plugins.git import Git

_MOST_BYTES = 4 << 20  # of a file
_MOST_IN_ALL = 128 << 20
_MOST_OF_ONE = 600  # characters of a declaration
_MOST_SAID = 300  # changes; a library whose every name changed is not read line by line
_NOT_OFFERED = {"example", "examples", "demo", "demos", "benchmark", "benchmarks", "bench", "doc", "docs", "detail", "details", "internal", "private", "impl", "tools", "scripts"}
_ABOUT_THE_BUILD = {"setup.py", "conftest.py", "conanfile.py", "noxfile.py", "tasks.py"}
_TITLES = (("removed", "Removed"), ("changed", "Changed"), ("added", "Added"))


def offered(paths: Iterable[str]) -> set[str]:
    """Those others read to use the library: its headers, the ones of its `include` folders when it has some, and the modules of its Python packages.

    simplify: by where the files are. What a build installs would say it, once the release was configured too."""
    own = [path for path in paths if not _is_beside(path)]
    headers = {path for path in own if path.lower().endswith(HEADERS) and not path.lower().endswith("_p.h")}
    public = {path for path in headers if "include" in path.split("/")[:-1]}
    return (public or headers) | _of_packages({path for path in own if path.endswith(".py")}, alone=not headers)


def _is_beside(path: str) -> bool:
    return is_vendored(path) or in_tests(path) or not _NOT_OFFERED.isdisjoint(path.lower().split("/")[:-1]) or path.rpartition("/")[2] in _ABOUT_THE_BUILD


def _of_packages(modules: set[str], alone: bool) -> set[str]:
    """Those of packages; without one, the modules at the top, as a library of one file: scripts when they are `alone` no more."""
    inside = {path for path in modules if f"{path.rpartition('/')[0]}/__init__.py".lstrip("/") in modules and "/" in path}
    return inside if inside or not alone else {path for path in modules if path.removeprefix("src/").removesuffix(".py").isidentifier()}


def releases(git: Git) -> list[str]:
    """The tags, the newest first."""
    code, out, error = git._run(["git", "for-each-ref", "--sort=-creatordate", "--format=%(refname:short)", "refs/tags"])
    if code != 0:
        raise ValueError(f"git cannot list the tags: {error.strip()}")
    return out.split()


def last_release(git: Git) -> str:
    code, out, _ = git._run(["git", "describe", "--tags", "--abbrev=0"])
    if code != 0:
        raise ValueError("this branch has no tag: say since which commit")
    return out.strip()


def interface_changes(git: Git, since: str, folder: str = "") -> list[Change]:
    """Blocks: a worker's work."""
    old, new = _texts_at(git, since, folder), _texts_now(git, folder)
    unread = {path for path, text in (*old.items(), *new.items()) if text is None}  # on one side: it would seem to come or to go
    old, new = ({path: text for path, text in some.items() if path not in unread} for some in (old, new))
    before = {path: _declared(path, text) for path, text in old.items()}
    after = {path: before[path] if old.get(path) == text else _declared(path, text) for path, text in new.items()}
    return compare(_all_of(before), _all_of(after))


def _all_of(by_file: dict[str, list[Declared]]) -> Iterable[Declared]:
    return (each for _path, declared in sorted(by_file.items()) for each in declared)


def _declared(path: str, text: str) -> list[Declared]:
    return python_declarations(text, path) if path.lower().endswith(".py") else cpp_declarations(text, path)


def _asked(paths: Iterable[str], folder: str) -> set[str]:
    return {path for path in offered(paths) if not folder or path.startswith(f"{folder.strip('/')}/")}


def _texts_at(git: Git, commit: str, folder: str) -> dict[str, str | None]:
    """By path; None for what cannot be read."""
    code, whole, _ = git._run(["git", "rev-parse", "--verify", "-q", "--end-of-options", f"{commit}^{{commit}}"])
    if code != 0:
        raise ValueError(f"no commit nor tag {commit!r}")
    named = {}
    for row in _listed(git, "ls-tree", "-r", "-z", whole.strip()):
        about, _, path = row.partition(b"\t")
        mode, kind, name = about.decode().split(" ")
        if kind == "blob" and mode != "120000":
            named[os.fsdecode(path)] = name
    named = {path: named[path] for path in _asked(named, folder)}
    sizes = _sizes(git, sorted(set(named.values())))
    small = [name for name, size in sizes.items() if size <= _MOST_BYTES]
    if sum(sizes[name] for name in small) > _MOST_IN_ALL:
        raise ValueError("that is too much to compare: ask for one folder")
    texts = _blobs(git, small, _text) if small else {}
    return {path: texts.get(name) for path, name in named.items()}


def _texts_now(git: Git, folder: str) -> dict[str, str | None]:
    texts: dict[str, str | None] = {}
    names = {os.fsdecode(name) for name in _listed(git, "ls-files", "-z", "--cached", "--others", "--exclude-standard")}
    for path in _asked(names, folder):
        try:
            texts[path] = _text(read_regular(git.root / path, _MOST_BYTES, allow_symlink=False))
        except FileNotFoundError:
            continue
        except (OSError, ValueError):  # a link, or no source of anybody's hand
            texts[path] = None
    return texts


def _listed(git: Git, *what: str) -> list[bytes]:
    code, out, error = git._run_bytes(["git", *what], timeout=60)
    if code != 0:
        raise ValueError(f"git cannot list the files: {error.decode('utf-8', 'replace').strip()}")
    return [row for row in out.split(b"\0") if row]


def _text(data: bytes) -> str:
    """The same way for both sides: what is not UTF-8 in a comment is no change."""
    return data.decode("utf-8", "replace").replace("\r\n", "\n")


def summary(changes: list[Change], since: str) -> str:
    if not changes:
        return f"The interface is as it was at {since}"
    breaks = sum(bool(change.breaks) for change in changes)
    counts = Counter(change.kind for change in changes)
    said = ", ".join(f"{counts[kind]} {kind}" for kind, _title in _TITLES if counts[kind])
    return f"Since {since}: {breaks or 'nothing'} {'breaks' if breaks < 2 else 'break'} the code of others ({said})"


def as_markdown(changes: list[Change], since: str) -> str:
    """Those that break first, each with its place today, or in the release when it is gone."""
    lines = [f"# {_plain(summary(changes, since))}", ""]
    for breaking, title in ((True, "Breaks the code of others"), (False, "Breaks nothing")):
        some = [change for change in changes if bool(change.breaks) == breaking]
        if some:
            lines += [f"## {title}", ""]
        for kind, name in _TITLES:
            of_kind = [change for change in some if change.kind == kind]
            if of_kind:
                lines += [f"### {name} ({len(of_kind)})", "", *(line for change in of_kind[:_MOST_SAID] for line in _change_lines(change)), ""]
            if len(of_kind) > _MOST_SAID:
                lines += [f"And {len(of_kind) - _MOST_SAID} more: ask for one folder.", ""]
    return "\n".join(lines)


def _change_lines(change: Change) -> list[str]:
    now = change.new or change.old
    place = f"[{_plain(now.path)}:{now.line}]({_address(now.path)}#L{now.line})" if change.new else f"{_plain(now.path)}:{now.line} then"
    why = f": {_plain(change.breaks)}" if change.breaks not in ("", GONE) else ""
    derived = " (for derived classes)" if now.protected else ""
    first = f"- {_code(change.name)}{derived}{why} \u00b7 {place}"
    if change.old and change.new:
        return [first, f"  - was {_code(shorten(change.old.said))}", f"  - is {_code(shorten(change.new.said))}"]
    return [f"{first} \u00b7 {_code(shorten(now.said))}"]


def shorten(said: str) -> str:
    """On one line, whatever a string in it holds."""
    line = " ".join(said.split())
    return line if len(line) <= _MOST_OF_ONE else f"{line[:_MOST_OF_ONE]}\u2026"


def _address(path: str) -> str:
    return urllib.parse.quote(path, errors="surrogateescape")


def _code(text: str) -> str:
    return f"`{_printable(text).replace('`', '')}`"


def _plain(text: str) -> str:
    return re.sub(r"([\\`*_\[\]<>&~|])", r"\\\1", _printable(text))


def _printable(text: str) -> str:
    """Without what ends a line, or is half a character: a file may have any name."""
    return "".join(sign if sign.isprintable() else "\ufffd" for sign in text)


class InterfaceCommands:
    def __init__(self, core, git: Git):
        self._git = git
        core.commands.command("code.interface_changes")(self.changes)

    def changes(self, since: str = "", folder: str = "", only_breaking: bool = False) -> str:
        """What the public interface of the project's library became since a release: classes, functions, members and types that were removed,
        changed or added in its C++ headers and Python modules, those that break the code of its users first, each with the reason and both
        declarations. `since`: a tag or a commit, the last tag without it; today's files, saved, are compared with it. `folder`: only what is there."""
        since = since or last_release(self._git)
        found = interface_changes(self._git, since, folder)
        return as_markdown([change for change in found if change.breaks or not only_breaking], since)
