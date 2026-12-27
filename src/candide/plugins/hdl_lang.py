"""The code of Verilog and VHDL files. slang-server finds the files by itself. vhdl_ls (https://github.com/VHDL-LS/rust_hdl) has
to be told those of each library: a project without a vhdl_ls.toml gets one, kept in Candide's data folder and named by an
environment variable."""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
from collections import Counter
from collections.abc import Mapping
from functools import partial

from candide.core.core import Core
from candide.core.facts import Fact
from candide.core.files import read_regular, write_atomic
from candide.core.tools import tools_dir
from candide.core.workspace import is_vendored
from candide.plugins.hdl_check import SOURCE as CHECK
from candide.plugins.hdl_libraries import libraries_of, without_consequences
from candide.plugins.hdl_project import FILE as PROJECT, VHDL, Project, ProjectError, is_source, language_of, read_project, without_comments
from candide.plugins.lsp_language import LspLanguage, Spec

FILE = "vhdl_ls.toml"
_VARIABLE = "VHDL_LS_CONFIG"
_ASIDE = "related: "  # vhdl_ls says so where else to look for a message of another line
_MOST_BYTES = 4_000_000
_MOST_READ = 2_000  # files looked at for modules of a same name
_ENTITY = re.compile(r"^[ \t]*entity\s+(\w+)\s+is\b", re.IGNORECASE | re.MULTILINE)


def activate(core: Core):
    sift = partial(_not_said_twice, core)
    verilog = LspLanguage(core, Spec("verilog", sift=sift, follows_build=False))
    language = LspLanguage(core, Spec("vhdl", environment=partial(_environment, core), sift=sift, follows_build=False))
    known = _files(core)

    def changed(paths: set[str]) -> None:
        """The server reads its list when it starts."""
        nonlocal known
        if not any(path in (FILE, PROJECT) or language_of(path) == VHDL for path in paths):
            return
        there = _files(core)
        if FILE in paths or PROJECT in paths or there != known:
            known = there
            if not language.asleep:
                language.restart()

    unsubscribe = core.workspace.observe(changed)

    def stop() -> None:
        unsubscribe()
        language.stop()
        verilog.stop()

    return stop


def _not_said_twice(core: Core, path: str, facts: list[Fact]) -> list[Fact]:
    """What is checked at each save (hdl_check) has the better words: the server adds what that did not say of a line."""
    lines = {fact.location.range.start.line for fact in core.facts.of(path, "diagnostic") if fact.source == CHECK}
    said = without_consequences(facts) if language_of(path) == VHDL else facts
    return [fact for fact in said if fact.location.range.start.line not in lines and not fact.message.startswith(_ASIDE)]


def _files(core: Core) -> list[str]:
    return sorted(path for path in core.workspace.files() if language_of(path) == VHDL and is_source(path) and not is_vendored(path))


def _environment(core: Core) -> dict[str, str]:
    root = core.workspace.root
    if (root / FILE).is_file() or os.environ.get(_VARIABLE):
        return {}
    files = _files(core)
    texts = {path: _text(root / path) for path in files} if len(files) <= _MOST_READ else dict.fromkeys(files, "")
    written = tools_dir().parent / "vhdl" / f"{hashlib.sha256(str(root).encode('utf-8', 'surrogateescape')).hexdigest()[:32]}.toml"
    written.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(written, configuration(root, texts, _said_or_found(root, texts)))
    return {_VARIABLE: str(written)}


def _said_or_found(root: pathlib.Path, texts: Mapping[str, str]) -> Mapping[str, str]:
    try:
        said = read_project(root) if (root / PROJECT).is_file() else Project("", ())
        return libraries_of(root, said, texts, lambda file: texts[file.relative_to(root).as_posix()]).of
    except ProjectError:
        return {}  # it is said in the file


def _text(file: pathlib.Path) -> str:
    try:
        return read_regular(file, _MOST_BYTES, allow_symlink=False).decode("utf-8", "replace")
    except (OSError, ValueError):
        return ""


def configuration(root: pathlib.Path, texts: Mapping[str, str], libraries: Mapping[str, str]) -> str:
    """The files of the project's own `libraries`, and one library for the rest; when modules of a same name are in several files, as the
    lessons of a course may have, one for each folder."""
    named = Counter(name.lower() for path, text in texts.items() if path not in libraries for name in _ENTITY.findall(without_comments(path, text)))
    apart = any(count > 1 for count in named.values())
    folders: dict[str, list[str]] = {}
    named_so: dict[str, list[str]] = {}
    for path in texts:
        folder = path.rpartition("/")[0] if apart else ""
        there = named_so.setdefault(libraries[path], []) if path in libraries else folders.setdefault(folder, [])
        there.append(str(root / path))
    lists = [*named_so.items(), *((_library(at, folder), files) for at, (folder, files) in enumerate(folders.items()))]
    said = [f"{name}.files = {json.dumps(files, ensure_ascii=False)}" for name, files in lists]
    return "\n".join(["[libraries]", *said]) + "\n"


def _library(at: int, folder: str) -> str:
    return f"{re.sub(r'[^a-z0-9]+', '_', folder.lower()).strip('_') or 'project'}_{at}" if at or folder else "project"
