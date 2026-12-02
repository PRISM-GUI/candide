"""File-tree icons: Nerd Font glyphs, which PRISM draws from its mono font
(https://www.nerdfonts.com/cheat-sheet). Every glyph here is checked to be in that font."""

import pathlib

FOLDER = ""
FILE = ""

_PYTHON = ""
_C = ""
_CPP = ""
_HEADER = ""
_MARKDOWN = ""
_TEXT = ""
_CONFIG = ""
_IMAGE = ""
_ARCHIVE = ""
_SHELL = ""
_GIT = ""
_BUILD = ""
_LICENSE = ""

# Whole names first: they beat the extension (meson_options.txt is not plain text).
_BY_NAME = {
    "meson.build": _BUILD,
    "meson.options": _BUILD,
    "meson_options.txt": _BUILD,
    "cmakelists.txt": "",
    "dockerfile": "",
    ".gitignore": _GIT,
    ".gitattributes": _GIT,
    ".gitmodules": _GIT,
    "license": _LICENSE,
    "copying": _LICENSE,
}

_BY_EXTENSION = {
    ".py": _PYTHON, ".pyi": _PYTHON, ".pyx": _PYTHON,
    ".ipynb": "",
    ".c": _C,
    ".cc": _CPP, ".cpp": _CPP, ".cxx": _CPP, ".ixx": _CPP,
    ".h": _HEADER, ".hh": _HEADER, ".hpp": _HEADER, ".hxx": _HEADER,
    ".md": _MARKDOWN, ".markdown": _MARKDOWN,
    ".txt": _TEXT, ".rst": _TEXT,
    ".json": "",
    ".toml": "",
    ".yml": "", ".yaml": "",
    ".ini": _CONFIG, ".cfg": _CONFIG, ".wrap": _CONFIG, ".conf": _CONFIG,
    ".sh": _SHELL, ".bash": _SHELL, ".zsh": _SHELL,
    ".js": "", ".mjs": "",
    ".ts": "",
    ".html": "", ".htm": "",
    ".css": "",
    ".rs": "",
    ".go": "",
    ".png": _IMAGE, ".jpg": _IMAGE, ".jpeg": _IMAGE, ".gif": _IMAGE, ".svg": _IMAGE, ".bmp": _IMAGE,
    ".pdf": "",
    ".zip": _ARCHIVE, ".gz": _ARCHIVE, ".xz": _ARCHIVE, ".bz2": _ARCHIVE, ".zst": _ARCHIVE, ".tar": _ARCHIVE,
    ".lock": "",
}


def icon_for(name: str) -> str:
    """The icon of a file called `name`."""
    lowered = name.lower()
    return _BY_NAME.get(lowered) or _BY_EXTENSION.get(pathlib.PurePosixPath(lowered).suffix, FILE)
