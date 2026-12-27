"""A PlatformIO project: the environments of its platformio.ini, the one built when none is chosen, and how full the chip is
after a link. Pure, but for reading the file."""

from __future__ import annotations

import configparser
import fnmatch
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from candide.core.serial_port import FASTEST
from candide.core.workspace import names_a_project_file

FILE = "platformio.ini"
_DEFAULT_SPEED = 9600
_SPLIT = re.compile(r"[,\r\n]+")
_PATTERN = re.compile(r"[*?\[]")
_MOST_FILES = 200
_USAGE = re.compile(r"^(RAM|Flash):\s*\[[^\]]*\]\s*([0-9.]+)%\s*\(used ([0-9]+) bytes from ([0-9]+) bytes\)")


@dataclass(frozen=True)
class Environment:
    name: str
    platform: str = ""
    board: str = ""
    framework: str = ""
    speed: int = _DEFAULT_SPEED


def files_and_text(read: Callable[[str], str | None], there: Callable[[], Iterable[str]]) -> tuple[list[str], str]:
    """The files that make the project, and them as one: platformio.ini, then those its `extra_configs` name, each with its own. What a later one says
    counts, as it does for pio. `there`: the files of the project, for the names that are patterns."""
    waiting, tried, files, texts = [FILE], set(), [], []
    while waiting and len(tried) < _MOST_FILES:
        path = waiting.pop(0)
        if path in tried:
            continue
        tried.add(path)
        text = read(path) if names_a_project_file(path) else None
        said = _read(text) if text else None
        if said is None:
            continue
        files.append(path)
        texts.append(text)
        named = _words(said, "platformio", "extra_configs")
        meant = dict.fromkeys(each for name in named[:_MOST_FILES] for each in (_matching(name, there()) if _PATTERN.search(name) else [name]))
        waiting = [*(each for each in meant if each not in tried), *waiting][:_MOST_FILES]
    return files, "\n".join(texts)


def _matching(pattern: str, files: Iterable[str]) -> list[str]:
    fits = re.compile(fnmatch.translate(pattern)).match
    return sorted(path for path in files if fits(path) and path.count("/") == pattern.count("/"))


def _words(said: configparser.ConfigParser, section: str, name: str) -> list[str]:
    return [word.strip() for word in _SPLIT.split((said[section].get(name) if said.has_section(section) else "") or "") if word.strip()]


def environments(text: str) -> list[Environment]:
    """The environments of a platformio.ini; what one does not say comes from [env]. Broken text gives []."""
    return _environments(_read(text))


def default_name(text: str) -> str:
    """The environment built when none is chosen: the first of `default_envs` that there is, else the first environment."""
    said = _read(text)
    names = [environment.name for environment in _environments(said)]
    wanted = _words(said, "platformio", "default_envs") if said is not None else []
    return next((name for name in wanted if name in names), names[0] if names else "")


def usage(lines: Iterable[str]) -> str:
    """How full the chip is, from the two lines pio prints after a link: the flash first, then the RAM."""
    found = {}
    for line in lines:
        if match := _USAGE.match(line):
            found[match[1]] = match[2], match[3], match[4]
    parts = []
    for kind, name in (("Flash", "flash"), ("RAM", "RAM")):
        if kind in found:
            percent, used, total = found[kind]
            parts.append(f"{name} {percent}% ({used} of {total} bytes)")
    return ", ".join(parts)


def _read(text: str) -> configparser.ConfigParser | None:
    """As pio reads the file: ${...} stays as written, and a thing said twice is not broken."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read_string(text)
    except configparser.Error:
        return None
    return parser


def _environments(said: configparser.ConfigParser | None) -> list[Environment]:
    if said is None:
        return []
    return [
        Environment(
            section[4:],
            platform=_word(said, section, "platform"),
            board=_word(said, section, "board"),
            framework=_word(said, section, "framework"),
            speed=_speed(_word(said, section, "monitor_speed")),
        )
        for section in said.sections()
        if section.startswith("env:") and section[4:]
    ]


def _word(said: configparser.ConfigParser, section: str, name: str) -> str:
    """What the section says, else those it extends, the last named first as pio does, else [env]; "" for none."""
    waiting, seen = ["env", section], []
    while waiting:
        each = waiting.pop()
        if each in seen or not said.has_section(each):
            continue
        if word := said[each].get(name):
            return word
        seen.append(each)
        waiting += [part.strip() for part in _SPLIT.split(said[each].get("extends") or "")]
    return ""


def _speed(said: str) -> int:
    """monitor_speed as a number; the usual 9600 when there is none."""
    try:
        speed = int(said)
    except ValueError:
        return _DEFAULT_SPEED
    return speed if 0 < speed <= FASTEST else _DEFAULT_SPEED
