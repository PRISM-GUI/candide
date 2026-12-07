"""Terminal escapes: what tools are asked to print, and how to take it out again."""

COLOUR_ENV = {"CLICOLOR_FORCE": "1", "FORCE_COLOR": "1", "PY_COLORS": "1", "PYTHON_COLORS": "1"}

_FINAL = range(0x40, 0x7F)


def strip_ansi(line: str) -> str:
    """The visible text of `line`, as PRISM's AnsiDecoder (src/text/ansi.cpp) sees it: escapes
    dropped, also when cut short, and a carriage return restarts the line at the next visible
    character (a progress bar redraws itself that way)."""
    text: list[str] = []
    mode = "text"
    restart = False
    for char in line:
        if mode == "text":
            if char == "\x1b":
                mode = "esc"
            elif char == "\r":
                restart = True
            else:
                if restart:
                    text.clear()
                    restart = False
                text.append(char)
        elif mode == "esc":
            mode = _after_esc(char)
        elif mode == "skip_one":
            mode = "text"
        elif mode == "csi":
            if char == "\x1b":
                mode = "esc"
            elif ord(char) in _FINAL:
                mode = "text"
        elif mode == "osc":
            if char == "\x07":
                mode = "text"
            elif char == "\x1b":
                mode = "osc_esc"
        elif mode == "osc_esc":
            mode = "text" if char == "\\" else _after_esc(char)
    return "".join(text)


def _after_esc(char: str) -> str:
    if char == "\x1b":
        return "esc"
    if char == "[":
        return "csi"
    if char == "]":
        return "osc"
    return "skip_one" if 0x20 <= ord(char) <= 0x2F else "text"
