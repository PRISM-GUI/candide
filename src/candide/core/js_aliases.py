"""The aliases of JavaScript and TypeScript imports (`@/a`): `paths` and `baseUrl` of a tsconfig.json or a jsconfig.json, with
what it extends inside the project (https://www.typescriptlang.org/docs/handbook/modules/reference.html#paths), and `imports` of
a package.json for the names that start with "#" (https://nodejs.org/api/packages.html#imports)."""

from __future__ import annotations

import functools
import json
import posixpath
import re
from collections.abc import Callable, Collection, Iterator
from typing import NamedTuple

from candide.core.js_files import file_of, said_alike

Move = Callable[[str], str | None]

_NAMES = ("tsconfig.json", "jsconfig.json")
_PACKAGE = "package.json"
_IS_CONFIG = re.compile(r"(?:ts|js)config(?:\.[\w.-]+)?\.json|package\.json")
_OF_A_PACKAGE = ("main", "module", "browser", "types", "typings", "bin", "files", "exports", "imports")  # what names its files
_NO_JSON = re.compile(r'(?P<string>"(?:[^"\\\n]|\\.)*+"?)|//[^\n]*|/\*(?:.*?\*/|.*)', re.DOTALL)
_LAST_COMMA = re.compile(r'(?P<string>"(?:[^"\\\n]|\\.)*+"?)|,(?=\s*[}\]])')
_LONGEST = 1_000_000
_DEEPEST = 10  # configurations that extend one another
_LEAF = "${configDir}"
_FOLDERS = ("include", "exclude", "files")


class Aliases(NamedTuple):
    """Paths from the project's top."""

    patterns: tuple[tuple[str, tuple[str, ...]], ...] = ()  # "@/*", ("src/*",)
    base: str | None = None  # where any other name is looked for


class _Literal(NamedTuple):
    """A path a configuration writes."""

    text: str
    folder: str  # it starts from
    folder_after: str  # that folder's name after the move
    may_leave_out: bool = False  # a suffix, or "index", as an import does


class _Said(NamedTuple):
    """What a configuration and those it extends say, before the paths have their base."""

    paths: dict[str, list[str]] | None = None
    paths_folder: str = ""
    base: str | None = None


def read_config(text: str) -> dict:
    """JSON with comments and commas after the last item; {} for what is none."""
    if len(text) > _LONGEST:
        return {}
    kept = _LAST_COMMA.sub(lambda match: match["string"] or "", _NO_JSON.sub(lambda match: match["string"] or " ", text))
    try:
        config = json.loads(kept)
    except (ValueError, RecursionError):
        return {}
    return config if isinstance(config, dict) else {}


class JsAliases:
    """The configurations among `files`, and what the imports by an alias become once `move` gave the files their names."""

    def __init__(self, files: Collection[str], read: Callable[[str], str | None], move: Move):
        self._files, self._move = files, move
        self._read = functools.cache(lambda path: read_config(read(path) or ""))
        self._said = functools.cache(lambda path: self._aliases_of(path))
        self._after = functools.cache(lambda path: self._moved_aliases(self._said(path)))

    def follow(self, path: str, name: str) -> tuple[bool, str | None]:
        """Whether `name`, imported by the file `path`, is one of the project; and what it becomes, None when it stays."""
        settings = (_PACKAGE,) if name.startswith("#") else _NAMES
        config = _governing(posixpath.dirname(path), self._files, settings)
        found = self._resolved(self._said(config), name, self._files) if config else None
        if found is None:
            return False, None
        now, importer = self._move(found) or found, self._move(path) or path
        config = _governing(posixpath.dirname(importer), self._files_after, settings)
        aliases = self._after(self._files_after[config]) if config else Aliases()
        if self._resolved(aliases, name, self._files_after) == now:
            return True, None
        said = (alias for alias in self._names_of(aliases, name, found, now) if self._resolved(aliases, alias, self._files_after) == now)
        # A package's "#a" may leave out the suffix, which Node wants in a path.
        alike = f"{posixpath.splitext(found)[0]}.js" if name.startswith("#") else name
        return True, next(said, None) or said_alike(alike, found, posixpath.relpath(now, posixpath.dirname(importer) or "."))

    @functools.cached_property
    def configs(self) -> set[str]:
        """Every configuration, those that others extend too."""
        waiting, found = [path for path in self._files if _IS_CONFIG.fullmatch(posixpath.basename(path))], set()
        while waiting:
            if (path := waiting.pop()) not in found:
                found.add(path)
                waiting += self._extended(path)
        return found

    def config_changes(self, path: str, text: str) -> Iterator[tuple[int, int, str | None]]:
        """The place in the configuration `path` of each folder or file that goes, and what it becomes; None when only the
        user can tell."""
        changes: dict[str, str | None] = {}
        for each in self._literals(path):
            now = self._literal_after(each)
            changes[each.text] = now if changes.get(each.text, now) == now else None
        for literal, now in changes.items():
            if now == literal:
                continue
            # simplify: the same words in another option change too ("types": ["src"]).
            places = [match.span(1) for match in re.finditer(rf'"({re.escape(literal)})"(?!\s*:)', text)]
            is_plain = now is not None and json.dumps(now, ensure_ascii=False) == f'"{now}"' and _LEAF not in literal
            yield from ((start, end, now if is_plain else None) for start, end in places or [(0, 0)])

    # What the configurations say

    def _aliases_of(self, path: str) -> Aliases:
        if posixpath.basename(path) == _PACKAGE:
            return self._names_of_a_package(path)
        said = self._merged(path, posixpath.dirname(path), 0)
        if said.paths is None and said.base is None:
            referenced = map(self._said_by_reference, self._references(path))
            said = next((each for each in referenced if each.paths is not None or each.base is not None), said)
        folder = said.paths_folder if said.base is None else said.base
        leaf = posixpath.dirname(path)
        patterns = ((pattern, tuple(_target(folder, leaf, each) for each in targets)) for pattern, targets in (said.paths or {}).items())
        return Aliases(tuple(patterns), said.base)

    def _names_of_a_package(self, path: str) -> Aliases:
        folder, names = posixpath.dirname(path), _dict(self._read(path).get("imports"))
        inside = ((name, tuple(_joined(folder, each) for each in _leaves(targets) if each.startswith("./"))) for name, targets in names.items())
        return Aliases(tuple(inside))

    def _said_by_reference(self, path: str) -> _Said:
        return self._merged(path, posixpath.dirname(path), 0)

    def _merged(self, path: str, leaf: str, depth: int) -> _Said:
        said = _Said()
        if depth < _DEEPEST:
            for parent in self._extended(path):
                above = self._merged(parent, leaf, depth + 1)
                said = _Said(*(above[:2] if above.paths is not None else said[:2]), said.base if above.base is None else above.base)
        folder, options = posixpath.dirname(path), _dict(self._read(path).get("compilerOptions"))
        if isinstance(options.get("paths"), dict):
            said = said._replace(paths={key: _texts(targets) for key, targets in options["paths"].items()}, paths_folder=folder)
        if isinstance(base := options.get("baseUrl"), str):
            said = said._replace(base=_target(folder, leaf, base))
        return said

    def _extended(self, path: str) -> list[str]:
        return self._configs_named(path, _texts(self._read(path).get("extends")))

    def _references(self, path: str) -> list[str]:
        """A tsconfig.json may only name those of its parts: `{"files": [], "references": [{"path": "./tsconfig.app.json"}]}`."""
        return self._configs_named(path, _referenced(self._read(path)))

    def _configs_named(self, path: str, names: list[str]) -> list[str]:
        found = (self._config_named(posixpath.dirname(path), name) for name in names if name.startswith("."))
        return [each for each in found if each is not None]

    def _config_named(self, folder: str, name: str) -> str | None:
        whole = _joined(folder, name)
        return next((each for each in (whole, f"{whole}.json", _joined(whole, "tsconfig.json")) if each in self._files), None)

    # What a name is, and what else it may be called

    def _resolved(self, aliases: Aliases, name: str, files: Collection[str]) -> str | None:
        for pattern, targets in sorted(aliases.patterns, key=lambda each: ("*" in each[0], -each[0].find("*"))):
            star = _between(pattern, name)
            if star is not None:
                found = next(filter(None, (file_of(posixpath.normpath(target.replace("*", star)), files) for target in targets)), None)
                if found is not None:
                    return found
                break  # TypeScript tries the best pattern only
        return None if aliases.base is None else file_of(_joined(aliases.base, name), files)

    def _names_of(self, aliases: Aliases, name: str, found: str, now: str) -> Iterator[str]:
        """What `now` may be called, first as `name` calls `found`."""
        by_base = [] if aliases.base is None else [("*", (posixpath.join(aliases.base, "*"),))]
        patterns = sorted([*aliases.patterns, *by_base], key=lambda each: (_between(each[0], name) is None, each[0] == "*"))
        for path in dict.fromkeys((posixpath.normpath(said_alike(name, found, now)), now)):
            for pattern, targets in patterns:
                stars = (_between(target, path) for target in targets)
                yield from (pattern.replace("*", star) for star in stars if star is not None)

    # After the move

    @functools.cached_property
    def _files_after(self) -> dict[str, str]:
        """Each file's new name, and its name of before."""
        return {self._move(path) or path: path for path in self._files}

    def _moved_aliases(self, aliases: Aliases) -> Aliases:
        patterns = tuple((pattern, tuple(self._moved_target(each) for each in targets)) for pattern, targets in aliases.patterns)
        return Aliases(patterns, None if aliases.base is None else self._move(aliases.base) or aliases.base)

    def _moved_target(self, target: str) -> str:
        """`src/*` once the folder `src` has another name."""
        head, star, tail = target.partition("*")
        if star:
            folder, slash, start = head.rpartition("/")
            return f"{self._move(folder) or folder}{slash}{start}{star}{tail}"
        found = file_of(target, self._files)
        if found is None or not (now := self._move(found)):
            return self._move(target) or target
        return posixpath.normpath(said_alike(target, found, now))

    def _literals(self, path: str) -> Iterator[_Literal]:
        config, folder = self._read(path), posixpath.dirname(path)
        here = folder, posixpath.dirname(self._move(path) or path)
        if posixpath.basename(path) == _PACKAGE:
            yield from (_Literal(text, *here, True) for name in _OF_A_PACKAGE for text in _leaves(config.get(name)))
            return
        options = _dict(config.get("compilerOptions"))
        for each in (*(options.get(name) for name in ("baseUrl", "rootDir", "rootDirs")), *(config.get(name) for name in _FOLDERS)):
            yield from (_Literal(text, *here) for text in _texts(each))
        yield from (_Literal(text, *here) for text in (*_texts(config.get("extends")), *_referenced(config)) if text.startswith("."))
        base = self._merged(path, folder, 0).base
        start = here if base is None else (base, self._move(base) or base)
        yield from (_Literal(text, *start, True) for targets in _dict(options.get("paths")).values() for text in _texts(targets))

    def _literal_after(self, written: _Literal) -> str:
        literal, whole = written.text, _joined(written.folder, written.text.replace(_LEAF, "."))
        if written.may_leave_out or "*" in whole:
            now = self._moved_target(whole)
        else:  # `extends` may leave out .json
            now = self._move(whole) or (self._move(f"{whole}.json") or whole).removesuffix("" if whole.endswith(".json") else ".json")
        said = posixpath.relpath(now or ".", written.folder_after or ".")
        if whole.startswith("../") or said == posixpath.normpath(literal):
            return literal
        return ("./" if literal.startswith("./") and not said.startswith(".") else "") + said + ("/" if literal.endswith("/") else "")


def _governing(folder: str, files: Collection[str], names: tuple[str, ...]) -> str | None:
    """The configuration of the nearest folder above that has one."""
    while True:
        if found := next((path for name in names if (path := posixpath.join(folder, name)) in files), None):
            return found
        if not folder:
            return None
        folder = posixpath.dirname(folder)


def _between(pattern: str, name: str) -> str | None:
    """What the "*" of `pattern` stands for in `name`; "" for a pattern without one that is `name`."""
    head, star, tail = pattern.partition("*")
    if not star:
        return "" if name == pattern else None
    is_like = name.startswith(head) and name.endswith(tail) and len(name) >= len(head) + len(tail)
    return name[len(head) : len(name) - len(tail)] if is_like else None


def _target(folder: str, leaf: str, name: str) -> str:
    return _joined(leaf, name[len(_LEAF) :].lstrip("/")) if name.startswith(_LEAF) else _joined(folder, name)


def _joined(folder: str, name: str) -> str:
    """From the project's top, which is ""."""
    path = posixpath.normpath(posixpath.join(folder, name))
    return "" if path == "." else path


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _texts(value: object) -> list[str]:
    return [each for each in (value if isinstance(value, list) else [value]) if isinstance(each, str)]


def _leaves(value: object, depth: int = 0) -> list[str]:
    """The texts of a package's `{"node": "./a.js", "default": ["./b.js"]}`, in order."""
    if isinstance(value, str) or depth == _DEEPEST:
        return _texts(value)
    inside = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return [text for each in inside for text in _leaves(each, depth + 1)]


def _referenced(config: dict) -> list[str]:
    references = config.get("references")
    return [text for each in (references if isinstance(references, list) else []) for text in _texts(_dict(each).get("path"))]
