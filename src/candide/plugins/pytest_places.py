"""Where pytest runs when one Python cannot import the project's tests: the folders of the copies of a package that the
others have too. Pure: no process, and nothing here reads the disk."""

from __future__ import annotations

import itertools
from collections.abc import Collection, Iterable, Iterator


def places(files: Iterable[str], packages: Collection[str], projects: Collection[str]) -> tuple[str, ...]:
    """The folders pytest runs in, one after another, when two of the tests `files` (the project's, from its own folder)
    would be imported under one name: `bodhi-client/tests/test_base.py` and `bodhi-server/tests/test_base.py` are both
    `tests.test_base` in one Python. `packages`: the folders that hold an `__init__.py`. `projects`: the folders that say
    how a project is made or tested, "" being the opened one. () when one Python takes them all."""
    outermost: dict[str, str] = {}  # folder -> the last folder of the packages it is in
    above: dict[str, str] = {}  # folder -> the project folder at or above it
    everywhere: dict[str, str] = {}
    found: dict[str, dict[str, str]] = {}  # place -> the names Python imports there -> what each one is
    clash = False
    for file in files:
        folder = _parent(file)
        top = _outermost_package(folder, packages, outermost)
        counted_from = _parent(top) if top else folder
        names = {_module_name(file, counted_from): file} | ({_name_of(top): top} if top else {})
        clash = clash or _differ(everywhere, names)
        everywhere |= names
        found.setdefault(_project_above(folder, projects, above) or counted_from, {}).update(names)
    kept = _without_inner_ones(found, projects) if clash else {}
    return tuple(kept) if len(kept) > 1 else ()


def _without_inner_ones(found: dict[str, dict[str, str]], projects: Collection[str]) -> dict[str, dict[str, str]]:
    """A folder of tests in another place is run with it, as `tests/api` beside `tests/test_a.py`: what it needs may be there.
    A project of its own is not, nor one whose names the other has too."""
    kept: dict[str, dict[str, str]] = {}
    for place in sorted(found):
        outer = None if place in projects else next((folder for folder in _above(place) if folder in kept), None)
        if outer is None or _differ(kept[outer], found[place]):
            kept[place] = dict(found[place])
        else:
            kept[outer] |= found[place]
    return kept


def _differ(known: dict[str, str], names: dict[str, str]) -> bool:
    return any(known.get(name, path) != path for name, path in names.items())


def _above(folder: str) -> Iterator[str]:
    while folder:
        folder = _parent(folder)
        yield folder


def place_of(places: Collection[str], path: str) -> str:
    """The longest place that `path` is, or is in; "" when it is in none of them."""
    return max((place for place in places if _holds(place, path)), key=len, default="")


def shared_out(places: tuple[str, ...], chosen: Iterable[str]) -> dict[str, list[str]]:
    """Which place runs what, the chosen names as pytest takes them there, the place in front cut off. Nothing chosen: every
    place, for all of its tests. A chosen folder runs the places in it whole (`[]`), and what is in it of the place it is in;
    a place that runs whole takes nothing more. What is in no place runs from the opened folder, "", as when there are none."""
    chosen = tuple(chosen)
    if not places or not chosen:
        return {place: [] for place in places}
    out: dict[str, list[str]] = {}
    whole: set[str] = set()
    for name in chosen:
        path = _parent_of_a_name(name)
        inside = [place for place in places if _holds(path, place)]
        whole.update(inside)
        place = place_of(places, path)
        if place != path and (place in places or not inside):
            out.setdefault(place, []).append(_no_option(name[len(place) + 1 :] if place else name))
    return {place: [] if place in whole else out[place] for place in dict.fromkeys((*places, "")) if place in whole or place in out}


def _no_option(name: str) -> str:
    return f"./{name}" if name.startswith("-") else name


def _parent_of_a_name(name: str) -> str:
    """What a chosen name runs, without the test in it: the file, or the folder."""
    return name.partition("::")[0]


def _holds(outer: str, path: str) -> bool:
    """Whether `path` is `outer` or is in it; "" holds them all."""
    return not outer or path == outer or path.startswith(f"{outer}/")


def _module_name(file: str, counted_from: str) -> str:
    """The name pytest imports `file` under, counted from `counted_from`: `tests.test_base`."""
    rest = file[len(counted_from) + 1 :] if counted_from else file
    rest = rest.removesuffix(".py")
    return rest.replace("/", ".")


def _outermost_package(folder: str, packages: Collection[str], known: dict[str, str]) -> str:
    """The last folder of the packages that `folder` is in; "" when it is in none of them."""
    if folder not in known:
        known[folder] = next(reversed(list(itertools.takewhile(packages.__contains__, (folder, *_above(folder))))), "")
    return known[folder]


def _project_above(folder: str, projects: Collection[str], known: dict[str, str]) -> str:
    """The nearest folder at or above `folder` that says how a project is made or tested; "" when there is none."""
    if folder not in known:
        known[folder] = next((each for each in (folder, *_above(folder)) if each in projects), "")
    return known[folder]


def _parent(folder: str) -> str:
    """The folder that holds `folder`; "" for one at the top."""
    return folder.rpartition("/")[0]


def _name_of(folder: str) -> str:
    """The last part of a folder's path: the name it is imported under, when it is a package."""
    return folder.rpartition("/")[2]
