"""How long ago something was, in words."""

_UNITS = (("year", 365 * 86400), ("month", 30 * 86400), ("week", 7 * 86400), ("day", 86400), ("hour", 3600), ("minute", 60))


def ago(then: float, now: float) -> str:
    passed = now - then
    for name, seconds in _UNITS:
        if passed >= seconds:
            count = int(passed // seconds)
            return f"{count} {name}{'s' if count > 1 else ''} ago"
    return "just now"
