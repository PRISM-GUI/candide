"""The elements of an XML file as the symbols of an outline. The file is anybody's, and may be half written: what was read before an
error is kept, and one that defines words of its own (entities) is read up to there, since those may unfold without end."""

from __future__ import annotations

from xml.parsers import expat

from candide.core.code_model import Symbol
from candide.core.location import Location, Position, Range

ELEMENT = "element"
_ENDINGS = (".xml", ".xsd", ".xsl", ".xslt", ".svg", ".svd", ".ui", ".qrc", ".plist")
_NAMED_BY = ("id", "name", "key", "title")  # the first of these says which one of its kind it is
_MOST = 5000
_LONGEST = 60


class _Enough(Exception):
    pass


def is_xml(path: str) -> bool:
    return path.lower().endswith(_ENDINGS)


def elements(path: str, text: str) -> list[Symbol]:
    """Each with all that is inside it, in the order of the file; the first ones of a very large file."""
    parser, found, ends, opened = expat.ParserCreate(), [], {}, []
    here = lambda: Position(parser.CurrentLineNumber - 1, parser.CurrentColumnNumber)

    def start(tag: str, attributes: dict[str, str]) -> None:
        if len(found) == _MOST:
            raise _Enough
        opened.append(len(found))
        found.append((_title(tag, attributes), here()))

    def end(tag: str) -> None:
        at = here()
        ends[opened.pop()] = Position(at.line, at.character + len(tag) + 3)

    def stop(*_said) -> None:
        raise _Enough

    parser.StartElementHandler, parser.EndElementHandler, parser.EntityDeclHandler = start, end, stop
    try:
        parser.Parse(text, True)
    except (expat.ExpatError, _Enough):
        pass
    last = Position(text.count("\n") + 1, 0)
    return [
        Symbol(title, ELEMENT, Location(path, Range(at, at)), extent=Range(at, ends.get(number, last)))
        for number, (title, at) in enumerate(found)
    ]


def _title(tag: str, attributes: dict[str, str]) -> str:
    name = next((attributes[key] for key in _NAMED_BY if attributes.get(key)), "")
    said = " ".join(f"{tag} {name}".split())
    return said if len(said) <= _LONGEST else said[: _LONGEST - 1] + "\u2026"
