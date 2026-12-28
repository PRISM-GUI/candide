"""What a pyproject.toml of Poetry says, in the places pip and uv read: `[project]`, `[dependency-groups]`, and the
options of the indexes it names. Nothing raises on what an untrusted file holds; only `is_package` reads a folder."""

from __future__ import annotations

import itertools
import pathlib
import re

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import Version

_NAME = re.compile(r"[A-Za-z0-9](?:[\w.-]{0,60}[A-Za-z0-9])?")  # of a package, an extra or a group: never an option
_VERSION = re.compile(r"(\d+(?:\.\d+)*)(?:\.\*|\.?[A-Za-z][\w.]*)?")  # 1.2.3, 1.2.*, 1.0b2: its numbers, then those
_SPACED = re.compile(r"(>=|<=|==|!=|~=|>|<|=)\s+")  # a space between an operator and its version
_SPECIFYING = re.compile(r"(>=|<=|==|!=|~=|>|<)([^\s,]+)")
_HTTPS = re.compile(r"https://[^\x00-\x20\"'<>\\^`{|}@]{1,190}")
_GIT = re.compile(r"(?!.*\.\.)git\+https://[^\x00-\x20\"'<>\\^`{|}@]+(?:@[\w][\w./-]*)?(?:#subdirectory=[\w][\w./-]*)?")
_MARKER = re.compile(r"[A-Za-z0-9_ .'\"()<>=!~,+-]{0,200}")
_MOST = 1000  # needs of a table: one may hold what another program wrote
_REPLACING = ("default", "primary", "")  # the priorities of a source that takes PyPI's place


def standard(said: dict) -> dict:
    """`said`, a parsed pyproject.toml, as a new dict: what `[tool.poetry]` says is in the standard places."""
    if not isinstance(said, dict) or not (poetry := _table(_table(said, "tool"), "poetry")):
        return dict(said) if isinstance(said, dict) else {}
    found, poetry = dict(said), _without_those_of_a_refused_index(poetry)
    if by_poetry(said):
        found["project"] = _project(poetry)
    if groups := _groups(poetry):
        found["dependency-groups"] = {**groups, **_table(said, "dependency-groups")}  # a group of its own is kept
    return found


def by_poetry(said: dict) -> bool:
    """Whether the file itself has no `[project]` table, but the dependencies Poetry keeps."""
    poetry = _table(_table(said, "tool"), "poetry")
    return isinstance(said, dict) and not isinstance(said.get("project"), dict) and isinstance(poetry.get("dependencies"), dict)


def _without_those_of_a_refused_index(poetry: dict) -> dict:
    """A need of an index that is not asked, as one that wants a password: PyPI may have another package of its name."""
    listed = poetry.get("source")
    refused = {str(each.get("name")) for each in (listed if isinstance(listed, list) else ()) if isinstance(each, dict) and each.get("url") and not _plain_address(each["url"])}

    def left(needs: dict) -> dict:
        return {name: need for name, need in needs.items() if isinstance(name, str) and not (isinstance(need, dict) and str(need.get("source")) in refused)}

    groups = {name: {**group, "dependencies": left(_table(group, "dependencies"))} for name, group in _table(poetry, "group").items() if isinstance(group, dict)}
    return {**poetry, "group": groups, **{key: left(poetry[key]) for key in ("dependencies", "dev-dependencies") if isinstance(poetry.get(key), dict)}}


def _project(poetry: dict) -> dict:
    """What `[project]` says of it: the name, the Python it takes, its dependencies and its extras."""
    needs = _table(poetry, "dependencies")
    found = {key: each for key, each in (("name", _name(poetry.get("name"))), ("requires-python", _version(needs.get("python")))) if each}
    kept = {name: need for name, need in itertools.islice(needs.items(), _MOST) if name != "python" and not (isinstance(need, dict) and need.get("optional") is True)}
    found["dependencies"] = [text for name, need in kept.items() for text in requirement(name, need)]
    plain = {re.sub(r"[-_.]+", "-", name).lower(): name for name in needs}
    for name, listed in itertools.islice(_table(poetry, "extras").items(), _MOST):
        texts = [text for each in (listed if isinstance(listed, list) else ()) if isinstance(each, str) and (key := plain.get(re.sub(r"[-_.]+", "-", each.partition("[")[0]).lower())) for text in requirement(key, needs[key])]
        if texts and _name(name):
            found.setdefault("optional-dependencies", {})[name] = texts
    return found


def _groups(poetry: dict) -> dict[str, list[str]]:
    """`[tool.poetry.group.NAME.dependencies]`, and the old `dev-dependencies` as the group "dev"."""
    found = {name: needs for name, group in itertools.islice(_table(poetry, "group").items(), _MOST) if (needs := [text for key, need in _table(group, "dependencies").items() for text in requirement(key, need)])}
    if old := [text for key, need in _table(poetry, "dev-dependencies").items() for text in requirement(key, need)]:
        found["dev"] = [*found.get("dev", ()), *old]
    return found


def requirement(name: str, need: object) -> list[str]:
    """The PEP 508 texts of one need, as Poetry writes it; none for what pip would take for an option, a path or a URL."""
    plain = _name(name)
    if not plain or need is None:
        return []
    if isinstance(need, list):
        return [text for each in itertools.islice(need, _MOST) for text in requirement(plain, each)]
    if isinstance(need, str):
        return _texted(plain, need, {})
    return _texted(plain, need.get("version", "*"), need) if isinstance(need, dict) else []


def _texted(name: str, version: str, need: dict) -> list[str]:
    """The text of one need of a table, with its extras, markers, Python and repository; none for what pip would not take."""
    said = need.get("extras")
    listed = [said] if isinstance(said, str) else said if isinstance(said, list) else []
    extras = [each for each in listed if _name(each)]
    text = specifier(version) if isinstance(version, str) else None
    if need.get("path") is not None or need.get("url") is not None or text is None or said is not None and len(extras) != len(listed):
        return []
    marked, asked = need.get("markers"), need.get("python")
    markers = marked.strip() if isinstance(marked, str) else ""
    if marked is not None and not (markers and _MARKER.fullmatch(markers)):
        return []
    python = "" if asked is None else _version(asked)
    parts = [_SPECIFYING.fullmatch(each) for each in (python or "").split(",") if each]
    where = _repository(need)
    if where is None or python is None or not all(parts) or any("*" in each[2] for each in parts):
        return []
    python = " and ".join(f'{"python_full_version" if each[2].count(".") > 1 else "python_version"} {each[1]} "{each[2]}"' for each in parts)
    marker = f"({python}) and ({markers})" if python and markers else python or markers
    found = (f"{name}[{','.join(extras)}]" if extras else name) + text + (f" @ {where}" if where else "")
    return [f"{found}{' ; ' if where else '; '}{marker}"] if marker else [found]


def _repository(need: dict) -> str | None:
    """`git+https://…@rev#subdirectory=…` for the repository a need names, "" for none, None for an address pip would not take."""
    asked = need.get("git")
    if asked is None:
        return ""
    revision = next((need[key] for key in ("rev", "tag", "branch") if isinstance(need.get(key), str) and need.get(key)), "")
    subfolder = need.get("subdirectory") or ""
    found = f"git+{asked}" + (f"@{revision}" if revision else "") + (f"#subdirectory={subfolder}" if subfolder else "")
    return found if isinstance(subfolder, str) and _GIT.fullmatch(found) else None


def specifier(said: str) -> str | None:
    """Poetry's version of a need as a PEP 440 one: "^1.2.3" is ">=1.2.3,<2.0.0", "" for any; None for what is not
    understood."""
    text = said.strip() if isinstance(said, str) and len(said) <= 200 else None
    if text is None:
        return None
    if text in ("", "*"):
        return ""
    parts = [[_one(each) for each in re.split(r"[,\s]+", _SPACED.sub(r"\1", part)) if each] for part in text.split("||")]
    sets = [_accepted(",".join(found)) if all(found) else None for found in parts]
    if None in sets or (len(sets) > 1 and "" in sets):
        return None
    together = sets[-1]
    for each in reversed(sets[:-1]):
        if (joined := _joined(each, together)) is None:
            break
        together = joined
    return together


def _joined(first: str, then: str) -> str | None:
    """Two alternatives of "||" as one, when the second goes on where the first ends: PEP 440 has no "or"; None otherwise."""
    (low, end), (start, high) = _bounds(first), _bounds(then)
    if not (low and end and start) or not Version(low[2:]) <= Version(start[2:]) <= Version(end[1:]):
        return None
    return ",".join(filter(None, (low, high)))


def _bounds(said: str) -> tuple[str, str]:
    """`>=1.2` and `<2` of a set that says nothing else."""
    parts = said.split(",")
    low, high = (next((each for each in parts if each.startswith(sign) and not each.startswith("<=")), "") for sign in (">=", "<"))
    return (low, high) if len(parts) == len([each for each in (low, high) if each]) else ("", "")


def _one(said: str) -> str | None:
    """One part of a version, as PEP 440 writes it."""
    if said.startswith("^") or said.startswith("~") and not said.startswith("~="):
        numbers = _VERSION.fullmatch(said[1:])
        if numbers is None:
            return None
        parts = [int(each) for each in numbers[1].split(".")]
        at = min(1, len(parts) - 1) if said[0] == "~" else next((place for place, each in enumerate(parts) if each), len(parts) - 1)
        upper = ".".join(map(str, [*parts[:at], parts[at] + 1, *[0] * (len(parts) - at - 1)]))
        return _accepted(f">={said[1:]},<{upper}")
    found = _SPECIFYING.fullmatch(said)
    if found:
        return said if _VERSION.fullmatch(found[2]) else None
    text = said[1:] if said.startswith("=") else said
    return f"=={text}" if text and _VERSION.fullmatch(text) else None


def _accepted(said: str) -> str | None:
    """It, when pip takes it; None for what it refuses."""
    try:
        SpecifierSet(said)
    except InvalidSpecifier:
        return None
    return said


def sources(said: dict) -> tuple[str, ...]:
    """pip's options for the indexes `[[tool.poetry.source]]` names: the one that takes PyPI's place, then the others."""
    poetry = _table(_table(said, "tool"), "poetry")
    listed = [each for each in (poetry.get("source") if isinstance(poetry.get("source"), list) else [])[:_MOST] if isinstance(each, dict)]
    needs = [_table(poetry, "dependencies"), _table(poetry, "dev-dependencies"), *(_table(group, "dependencies") for group in _table(poetry, "group").values())]
    asked = {need["source"] for each in needs for need in each.values() if isinstance(need, dict) and isinstance(need.get("source"), str)}
    taken = any(str(each.get("name", "")).lower() == "pypi" and _priority(each) in ("default", "primary") for each in listed)
    found: list[str] = []
    for source in listed:
        name, url, option = str(source.get("name", "")), _plain_address(source.get("url")), _priority(source)
        if name.lower() != "pypi" and url and (option != "explicit" or name in asked):
            found.append(f"{'--extra-index-url' if taken or option not in _REPLACING else '--index-url'} {url}")
            taken = taken or option in _REPLACING
    return tuple(found)


def _priority(source: dict) -> str:
    """What Poetry 1.5 and later says of a source; before, only `secondary` kept it from taking PyPI's place."""
    said = source.get("priority")
    return said.strip().lower() if isinstance(said, str) and said.strip() else "secondary" if source.get("secondary") is True else ""


def from_elsewhere(said: dict) -> set[str]:
    """The packages it takes from a folder, an address or an index of theirs: PyPI may have others of the same names."""
    poetry = _table(_table(said, "tool"), "poetry")
    needs = (_table(poetry, "dependencies"), _table(poetry, "dev-dependencies"), *(_table(group, "dependencies") for group in _table(poetry, "group").values()))
    apart = ("path", "url", "git", "source")
    return {name for each in needs for name, need in each.items() if any(isinstance(one, dict) and any(one.get(key) for key in apart) for one in (need if isinstance(need, list) else [need]))}


def is_none(said: dict) -> bool:
    """Whether Poetry says that the project is no package, but a folder of code."""
    return _table(_table(said, "tool"), "poetry").get("package-mode") is False


def is_package(root: pathlib.Path, said: dict) -> bool:
    """Whether Poetry can build it: `package-mode` is not false, and it finds the packages, given or by its name."""
    poetry = _table(_table(said, "tool"), "poetry")
    written = [re.sub(r"[-.]", "_", name), re.sub(r"[-.]", "_", name).lower()] if (name := _name(poetry.get("name"))) else []
    if not poetry or is_none(said):
        return False
    return bool(poetry.get("packages")) or any((folder / each).is_dir() or (folder / f"{each}.py").is_file() for each in written for folder in (root, root / "src"))


def _table(said: object, name: str) -> dict:
    found = said.get(name) if isinstance(said, dict) else None
    return found if isinstance(found, dict) else {}


def _name(said: object) -> str:
    return said if isinstance(said, str) and _NAME.fullmatch(said) else ""


def _plain_address(said: object) -> str:
    """It, when it is an https address that pip takes and nothing of it can be another option; "" otherwise."""
    return said if isinstance(said, str) and _HTTPS.fullmatch(said) else ""


def _version(said: object) -> str | None:
    return specifier(said if isinstance(said, str) else said.get("version") if isinstance(said, dict) else None)
