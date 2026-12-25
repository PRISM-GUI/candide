"""What a diagram's front matter, or its `%%{init: ...}%%`, sets, as YAML or as JSON: only the few settings a drawing follows."""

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
