"""The module a Django project keeps its settings in, as its `manage.py` names it. Pure."""

import re

_NAMED = re.compile(r"""^[^#\n]*DJANGO_SETTINGS_MODULE["']\]?\s*[,=]\s*["']([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)["']""", re.ASCII | re.MULTILINE)


def settings_of(manage_text: str) -> str:
    """"" when it names none, or one that Python cannot import."""
    named = _NAMED.search(manage_text)
    return named[1] if named else ""
