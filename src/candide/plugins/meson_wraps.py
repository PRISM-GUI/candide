"""Meson wrap files: read them, their status, and what an update may have dropped. Pure: files in,
values out, no subprocess."""

import configparser
import hashlib
import pathlib
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

_NO_MESON_BUILD = "ERROR: Subproject exists but has no meson.build file"
_NOT_COPIED = (
    "{name}: the files of its patch_directory are not in subprojects/{directory}, its meson.build among them. "
    "Select {name} in the Wraps tab of the Meson panel, then Copy Patch Files"
)
_HASH = ".meson-subproject-wrap-hash.txt"
_KINDS = ("wrap-file", "wrap-git", "wrap-hg", "wrap-svn", "wrap-redirect")

_PATCH_OF_WRAPDB = re.compile(r"https://wrapdb\.mesonbuild\.com/(?:v1/projects/[^/]+/([^/]+)/(\d+)/get_zip|v2/[^/]+_([^/_]+-\d+)/get_patch)$")
_ERROR = re.compile(r"(?P<path>(?:[A-Za-z]:)?[^:(]+)(?::\d+(?::\d+)?|\(\d+(?:,\d+)?\)) ?: (?:fatal )?error\b")


@dataclass(frozen=True)
class Wrap:
    name: str  # the .wrap file's stem
    kind: str  # its section: wrap-file, wrap-git, wrap-hg, wrap-svn, wrap-redirect, else unknown
    version: (
        str  # wrap-file: its version on WrapDB, "" for another; wrap-git: revision; else ""
    )
    directory: str  # the "directory" key, else the name
    wrapdb: bool  # a wrap-file of WrapDB (meson wrap update can update it)
    downloaded: bool  # subprojects/<directory> exists
    path: pathlib.Path  # the .wrap file


def read_wraps(root: pathlib.Path) -> list[Wrap]:
    """The subprojects' wraps (`*.wrap` files), sorted by name; none: []."""
    subprojects = pathlib.Path(root) / "subprojects"
    if not subprojects.is_dir():
        return []
    return [
        _wrap(path, subprojects)
        for path in sorted(subprojects.glob("*.wrap"), key=lambda p: p.stem)
    ]


def fails_in(lines: Iterable[str], wraps: Iterable[Wrap]) -> Wrap | None:
    """The library of WrapDB in which are all the errors that a compiler printed."""
    found = [match["path"].replace("\\", "/") for line in lines if (match := _ERROR.match(line))]
    inside = [re.search(r"(?:^|/)subprojects/([^/]+)/", path) for path in found]
    folders = {each and each[1] for each in inside}
    return next((wrap for wrap in wraps if wrap.wrapdb and folders == {wrap.directory}), None)


def parse_wrap_status(text: str) -> dict[str, str]:
    """The states of the lines `meson wrap status` prints, by name:
    "up to date", "outdated" or "unknown"."""
    status = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line == "Subproject status":
            continue
        name, _, rest = line.partition(" ")
        if rest.startswith("not up to date."):
            status[name] = "outdated"
        elif rest.startswith("up to date."):
            status[name] = "up to date"
        else:  # "not available in wrapdb." or "Wrap file not from wrapdb."
            status[name] = "unknown"
    return status


def lost_keys(before: str, after: str) -> dict[str, dict[str, str]]:
    """The keys (with their values) in `before` that a rewrite as `after` dropped, by section."""
    before_p, after_p = _parse(before), _parse(after)
    lost = {}
    for section in before_p.sections():
        for key, value in before_p.items(section):
            if key in before_p.defaults():
                continue
            if not (after_p.has_section(section) and after_p.has_option(section, key)):
                lost.setdefault(section, {})[key] = value
    return lost


def restore_keys(after: str, lost: dict[str, dict[str, str]]) -> str:
    """`after` with the `lost` keys written back at the end of their section (created if gone),
    every other line kept verbatim (no configparser round-trip, so comments survive)."""
    trailing = after.endswith("\n")
    lines = after.splitlines()
    for section, keys in lost.items():
        additions = [f"{key} = {value}" for key, value in keys.items()]
        lines = _append_to_section(lines, section, additions)
    return "\n".join(lines) + ("\n" if trailing else "")


def stale_copies(root: pathlib.Path, wrap: Wrap) -> list[str]:
    """The `packagefiles/<patch_directory>` files whose copy in the downloaded subproject is
    missing or differs, as sorted relative POSIX paths; [] when not downloaded or no patch_directory."""
    if not wrap.downloaded:
        return []
    patch_dir = _wrap_key(wrap.path, wrap.kind, "patch_directory")
    if not patch_dir:
        return []
    source = pathlib.Path(root) / "subprojects" / "packagefiles" / patch_dir
    if not source.is_dir():
        return []
    target = pathlib.Path(root) / "subprojects" / wrap.directory
    stale = []
    for file in source.rglob("*"):
        if not file.is_file():
            continue
        relative = file.relative_to(source).as_posix()
        copy = target / relative
        if not copy.is_file() or copy.read_bytes() != file.read_bytes():
            stale.append(relative)
    return sorted(stale)


def copies_and_diffs(wrap: Wrap) -> bool:
    """A wrap with both a `patch_directory`, whose files are copied into the subproject, and `diff_files`: Meson applies
    the diffs to the copies that have them already."""
    return bool(_wrap_key(wrap.path, wrap.kind, "patch_directory") and _wrap_key(wrap.path, wrap.kind, "diff_files"))


def made_of_another_wrap(wrap: Wrap) -> bool:
    """Whether the wrap file changed since its folder was downloaded: Meson then warns, and builds what is there.
    https://github.com/mesonbuild/meson/blob/master/mesonbuild/wrap/wrap.py"""
    try:
        kept = (wrap.path.parent / wrap.directory / _HASH).read_text(encoding="utf-8").strip()
        now = hashlib.sha256(wrap.path.read_text(encoding="utf-8").encode()).hexdigest()
    except (OSError, UnicodeDecodeError):  # no such file: not downloaded, or not by Meson
        return False
    return kept != now


def with_the_patch_files(line: str, root: Callable[[], pathlib.Path]) -> list[str]:
    """After Meson's error that a subproject has no meson.build, which wrap's patch files were not copied into its folder,
    and what copies them. `root`: the folder of `subprojects/`, read only then."""
    if _NO_MESON_BUILD not in line:
        return [line]
    folder = root()
    return [line, *(_NOT_COPIED.format(name=wrap.name, directory=wrap.directory) for wrap in read_wraps(folder) if "meson.build" in stale_copies(folder, wrap))]


def _wrap(path: pathlib.Path, subprojects: pathlib.Path) -> Wrap:
    name = path.stem
    text = _read(path)
    if text is None:
        return Wrap(
            name, "unknown", "", name, False, (subprojects / name).is_dir(), path
        )
    try:
        parser = _parse(text)
    except configparser.Error:
        return Wrap(
            name, "unknown", "", name, False, (subprojects / name).is_dir(), path
        )
    sections = parser.sections()
    kind = sections[0] if sections and sections[0] in _KINDS else "unknown"
    directory = _value(parser, kind, "directory") or name
    return Wrap(
        name,
        kind,
        _version(parser, kind),
        directory,
        kind == "wrap-file" and bool(_version(parser, kind)),
        (subprojects / directory).is_dir(),
        path,
    )


def _version(parser, kind) -> str:
    if kind == "wrap-file":
        return _value(parser, kind, "wrapdb_version") or _version_in(_value(parser, kind, "patch_url"))
    if kind == "wrap-git":
        return _value(parser, kind, "revision")
    return ""


def _version_in(patch_url: str) -> str:
    """Before Meson 0.60 a wrap of WrapDB said its version in the address of its patch only."""
    return "-".join(filter(None, match.groups())) if (match := _PATCH_OF_WRAPDB.match(patch_url)) else ""


def _value(parser, section, key) -> str:
    if section in _KINDS and parser.has_section(section):
        return parser.get(section, key, fallback="")
    return ""


def _wrap_key(path: pathlib.Path, section: str, key: str) -> str:
    text = _read(path)
    if text is None:
        return ""
    try:
        parser = _parse(text)
    except configparser.Error:
        return ""
    return _value(parser, section, key)


def _read(path: pathlib.Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _parse(text: str) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(text)
    return parser


def _append_to_section(
    lines: list[str], section: str, additions: list[str]
) -> list[str]:
    header = f"[{section}]"
    idx = next((i for i, line in enumerate(lines) if line.strip() == header), None)
    if idx is None:  # the section is gone: create it at the end
        lines.append(header)
        lines.extend(additions)
        return lines
    end = len(lines)
    for i in range(idx + 1, len(lines)):
        if lines[i].strip().startswith("["):
            end = i
            break
    insert_at = end
    while insert_at > idx + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    lines[insert_at:insert_at] = additions
    return lines
