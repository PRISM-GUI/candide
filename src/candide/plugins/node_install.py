"""Why npm, yarn or pnpm did not install the packages of a project, in one sentence out of what they print."""

from __future__ import annotations

import re
from collections.abc import Iterable
from itertools import islice

from candide.core.ansi import strip_ansi
from candide.plugins.pnpm_scripts import held_back

_NPM = re.compile(r"npm (?:error|ERR!) ?(?P<said>.*)")
_NPM_CODE = re.compile(r"code (?P<code>\S+)")
_NPM_KEYS = re.compile(r"(?:notarget|engine|notsup|enoent|network|JSON\.parse) (?=\S)")
_NPM_FACTS = ("code ", "syscall ", "errno ", "path ", "command ")
_NPM_PEER = "Could not resolve dependency:"
_NPM_PATH = re.compile(r"path .*[\\/]node_modules[\\/](?P<name>(?:@[^\\/\s]+[\\/])?[^\\/\s]+)$")
_YARN = re.compile(r"error (?:Error: )?(?!Command failed)(?P<said>\S.*)")
_YARN_PATH = re.compile(r"error .*[\\/]node_modules[\\/](?P<name>(?:@[^\\/\s]+[\\/])?[^\\/\s:]+): Command failed")
_PNPM = re.compile(r"\s*\u2570\u2500+\u25b6 (?:Failed to resolve dependency tree: )?(?P<said>\S.*)")
_PNPM_SCRIPT = re.compile(r"(?:.*[\\/]node_modules[\\/])?(?P<name>(?:@[^\\/\s]+[\\/])?[^\\/\s]+) (?:pre|post)?install: ")
_OLD_PNPM = re.compile(r"\s*ERR_PNPM_(?P<code>\w+)\s+(?P<said>\S.*)")
_MOST = 5_000  # lines, from the end


def reason(lines: Iterable[str]) -> str:
    """ "npm says: No matching version found for lodash@^99."; "" when it does not say, or when a package's own script failed, whose words tell more."""
    plain = _plain(lines)
    if held_back(plain) or script_failed(plain):
        return ""
    return _of_npm(plain) or _first(_YARN, plain, "yarn") or _of_pnpm(plain)


def script_failed(lines: Iterable[str]) -> str:
    """The package whose own install script failed: "sharp"; "" for none."""
    plain = _plain(lines)
    of_npm = [match["said"] for match in map(_NPM.match, plain) if match]
    if "command failed" in of_npm:
        return next((match["name"].replace("\\", "/") for match in map(_NPM_PATH.match, of_npm) if match), "")
    of_yarn = next((match["name"] for match in map(_YARN_PATH.match, plain) if match), "")
    if of_yarn or not any("LIFECYCLE" in line for line in plain):
        return of_yarn.replace("\\", "/")
    said = (match["said"] for match in map(_PNPM.match, plain) if match)
    return next((match["name"].replace("\\", "/") for match in map(_PNPM_SCRIPT.match, said) if match), "")


def _plain(lines: Iterable[str]) -> list[str]:
    return [strip_ansi(line).rstrip() for line in list(lines)[-_MOST:]]


def _of_npm(lines: list[str]) -> str:
    said = [match["said"].strip() for match in map(_NPM.match, lines) if match]
    code = next((match["code"] for match in map(_NPM_CODE.fullmatch, said) if match), "")
    if not code or code.isdecimal():  # what a script ended with
        return ""
    if _NPM_PEER in said and (peer := next(islice(said, said.index(_NPM_PEER) + 1, None), "")):
        return f"npm says: {_NPM_PEER} {peer}"
    first = next((line for line in said if line and not line.startswith(_NPM_FACTS)), "")
    return f"npm says: {_NPM_KEYS.sub('', first, count=1)}" if first else ""


def _of_pnpm(lines: list[str]) -> str:
    return _first(_PNPM, lines, "pnpm") or _first(_OLD_PNPM, lines, "pnpm")


def _first(shape: re.Pattern, lines: list[str], tool: str) -> str:
    return next((f"{tool} says: {match['said']}" for match in map(shape.match, lines) if match), "")
