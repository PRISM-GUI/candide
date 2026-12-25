"""What the colours of the diagrams mean, in the words their legends show. PRISM lists only those a diagram uses."""

FAMILIES = [
    ("function", "function"),
    ("method", "method"),
    ("class", "class"),
    ("folder", "folder"),
    ("file", "file"),
    ("external", "outside the project"),
    ("outside", "outside this folder"),
    ("unavailable", "no answer"),
    ("unchecked", "not checked"),
    ("more", "more of them"),
]
USES = [
    ("normal", "uses"),
    ("flagged", "uses back: closes a circle"),
    ("muted", "uses, also by way of another"),
]
CALLS = [("normal", "calls or extends")]
CHECKED = [
    ("normal", "the code agrees"),
    ("flagged", "not found in the code"),
    ("muted", "not checked"),
]
NAMES_NO_CODE = ("", "names no code")
