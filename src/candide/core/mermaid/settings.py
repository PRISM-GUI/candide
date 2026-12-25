"""What a diagram's front matter, or its `%%{init: ...}%%`, sets, as YAML or as JSON: only the few settings a drawing follows."""

import itertools
import re

_VALUE = r"""["']?\s{0,9}:\s{0,9}(?:"([^"\n]*)"|'([^'\n]*)'|([^\s"',}{]+))"""
_LONGEST = 200


def setting(settings: str, name: str) -> str:
    """"" when it is not set."""
    found = re.search(rf"\b{name}\b{_VALUE}", settings)
    return (found[1] or found[2] or found[3] or "")[:_LONGEST] if found else ""


def is_on(settings: str, name: str, default: bool = True) -> bool:
    return setting(settings, name).lower() != "false" if default else setting(settings, name).lower() == "true"


def title_above(settings: str) -> str:
    """`title:` of a front matter, whose value may have no quotes around its words."""
    found = re.search(r"^title:[ \t]*(\S.*)$", settings, re.MULTILINE)
    return found[1] if found else ""


_PAIR = re.compile(r"""^[ \t]*+(?:"([^"\n]++)"|'([^'\n]++)'|([^\s"':,{}][^"':,{}\n]*+))[ \t]{0,9}:[ \t]{0,9}["']?([^\s"',{}]++)""", re.MULTILINE)
_MOST_PAIRS = 200


def pairs(settings: str, name: str) -> dict[str, str]:
    """Those of a mapping: the more indented lines under its name, or what its `{ ... }` holds."""
    found = re.search(rf"""^(?P<indent>[ \t]*).{{0,200}}?\b{name}\b["']?\s{{0,9}}:""", settings, re.MULTILINE)
    if found is None:
        return {}
    rest = settings[found.end() :]
    if rest.lstrip().startswith("{"):
        said = rest.lstrip()[1:].partition("}")[0].replace(",", "\n")
    else:
        inside = itertools.takewhile(lambda line: not line.strip() or _indent(line) > len(found["indent"]), rest.partition("\n")[2].split("\n"))
        said = "\n".join(inside)
    return {(m[1] or m[2] or m[3]).strip(): m[4] for m in itertools.islice(_PAIR.finditer(said), _MOST_PAIRS)}


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())
