"""gitGraph: commits on their branches, with merges and cherry-picks."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from candide.core.mermaid.builder import Builder
from candide.core.mermaid.model import Commit, GitGraph
from candide.core.mermaid.text import bare_lines, is_aside, short_label

HEADER = re.compile(r"^gitGraph\s*(?P<direction>LR|TB|BT)?\s*:?$")
MOST_COMMITS, MOST_BRANCHES = 200, 20
_MAIN = "main"
_MAIN_NAME = re.compile(r"""\bmainBranchName\b["']?\s{0,9}:\s{0,9}(?:"([^"\n]+)"|'([^'\n]+)'|([^\s"',}]+))""")
_MAIN_ORDER = re.compile(r"""\bmainBranchOrder\b["']?\s{0,9}:\s{0,9}(\d{1,6})""")
_ORDER = re.compile(r"\d{1,6}")
_KINDS = {"NORMAL": "commit", "HIGHLIGHT": "highlight", "REVERSE": "reverse"}
_WORD = re.compile(r'\s*(?:(id|tag|type|msg|order|parent)\s{0,9}:\s{0,9})?("[^"]*"|[^\s":]+)')

Told = dict[str, list[str]]  # what is said of a commit, by its word; "" for what stands alone


@dataclass
class _Repository:
    branch: str
    orders: dict[str, float]  # each branch's place among the others
    heads: dict[str, int | None]  # and its last commit
    commits: list[Commit] = field(default_factory=list)

    @staticmethod
    def of(settings: str) -> _Repository:
        """`settings`: the front matter and the `%%{init}%%` lines."""
        name, order = _MAIN_NAME.search(settings), _MAIN_ORDER.search(settings)
        main = short_label(name[name.lastindex]) if name else _MAIN
        return _Repository(main, {main: float(order[1]) if order else 0.0}, {main: None})

    def add(self, told: Told, kind: str, *more_parents: int) -> None:
        head = self.heads[self.branch]
        parents = (*([] if head is None else [head]), *more_parents)
        said = {word: short_label(values[0]) for word, values in told.items() if values}
        if (id := said.get("id", "")) and any(commit.id == id for commit in self.commits):
            raise ValueError(f"there is a commit {id!r} already")
        message = said.get("msg", said.get("", ""))
        tags = tuple(map(short_label, told.get("tag", ())))
        self.heads[self.branch] = len(self.commits)
        self.commits.append(Commit(self.branch, parents, id, message, tags, kind))


def read(b: Builder, lines: list[tuple[int, str]]) -> None:
    """`lines`: numbered; the first is the header."""
    title = ""
    repository = _Repository.of("\n".join([b.settings, *(raw for _line, raw in lines if raw.lstrip().startswith("%%{"))]))
    for line, stmt in bare_lines(lines[1:]):
        word, _, rest = stmt.partition(" ")
        if is_aside(stmt):
            continue
        if word == "title":
            title = short_label(rest)
            continue
        try:
            _run(repository, word, _told(rest), stmt)
        except ValueError as error:
            b.error(line, str(error))
        if len(repository.commits) > MOST_COMMITS or len(repository.heads) > MOST_BRANCHES:
            b.error(line, f"a gitGraph has at most {MOST_COMMITS} commits and {MOST_BRANCHES} branches")
            break
    if not repository.commits and not b.errors:
        b.error(lines[0][0], 'nothing to draw: a gitGraph needs lines such as commit id: "first"')
    branches = sorted(repository.heads, key=repository.orders.__getitem__)
    b.chart = GitGraph(title, tuple(branches), tuple(repository.commits), HEADER.match(lines[0][1])["direction"] or "")


def _told(rest: str) -> Told | None:
    """None when it cannot be read to its end."""
    told: Told = {}
    at = 0
    while rest[at:].strip():
        m = _WORD.match(rest, at)
        if m is None:
            return None
        told.setdefault(m[1] or "", []).append(m[2].strip('"'))
        at = m.end()
    return told


def _run(repository: _Repository, word: str, told: Told | None, stmt: str) -> None:
    if told is None or word not in _COMMANDS:
        raise ValueError(f"cannot read this line: {stmt!r}")
    _COMMANDS[word](repository, told)


def _commit(repository: _Repository, told: Told) -> None:
    kind = _KINDS.get(told.get("type", ["NORMAL"])[0])
    if kind is None:
        raise ValueError("a commit's type is NORMAL, HIGHLIGHT or REVERSE")
    repository.add(told, kind)


def _name(told: Told) -> str:
    if not (names := told.get("")):
        raise ValueError("the name of a branch is missing")
    return short_label(names[0])


def _branch(repository: _Repository, told: Told) -> None:
    if (name := _name(told)) in repository.heads:
        raise ValueError(f"there is a branch {name!r} already")
    order = told.get("order", [""])[0]
    if order and not _ORDER.fullmatch(order):
        raise ValueError(f"a branch's order is a number: {short_label(order)!r}")
    # Without one, after the main branch as they are written, before those with an order of 1 or more.
    repository.orders[name] = float(order) if order else len(repository.heads) / (MOST_BRANCHES + 2)
    repository.heads[name] = repository.heads[repository.branch]
    repository.branch = name


def _known(repository: _Repository, told: Told) -> str:
    if (name := _name(told)) not in repository.heads:
        raise ValueError(f"no branch is called {name!r} yet: branch {name}")
    return name


def _checkout(repository: _Repository, told: Told) -> None:
    repository.branch = _known(repository, told)


def _merge(repository: _Repository, told: Told) -> None:
    head = repository.heads[_known(repository, told)]
    if head is None or head == repository.heads[repository.branch]:
        raise ValueError(f"{_name(told)!r} has nothing to merge in {repository.branch!r}")
    repository.add({word: values for word, values in told.items() if word}, "merge", head)


def _cherry_pick(repository: _Repository, told: Told) -> None:
    wanted = short_label(told.get("id", [""])[0])
    picked = next((commit for commit in repository.commits if wanted and commit.id == wanted), None)
    if picked is None:
        raise ValueError(f"no commit has the id {wanted!r}")
    message = f"{wanted} from {picked.branch}"
    repository.add({"tag": told.get("tag", []), "msg": [message]}, "cherry-pick")


_COMMANDS = {
    "commit": _commit, "branch": _branch, "checkout": _checkout, "switch": _checkout, "merge": _merge, "cherry-pick": _cherry_pick,
}
