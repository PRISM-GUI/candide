"""Labels as Mermaid shows them, and the shapes they are written in."""

import html
import re
import textwrap

CARD_WIDTH = 44  # characters: a longer line of a label goes on under it
CARD_LINES = 4  # a label of more makes a card too tall for the diagram to stay readable

IDENT = r"[A-Za-z_]\w*"

# Every shape Mermaid draws a node in; all are a card here. A longer bracket goes before its prefix.
SHAPES = (
    ("(((", ")))"), ("((", "))"), ("([", "])"), ("[[", "]]"), ("[(", ")]"), ("[/", "/]"), ("[/", "\\]"),
    ("[\\", "\\]"), ("[\\", "/]"), ("{{", "}}"), ("[", "]"), ("(", ")"), ("{", "}"), (">", "]"),
)
# The mindmap's own: a bang, a cloud.
MINDMAP_SHAPES = (("))", "(("), (")", "("), *SHAPES)


def _shape(start: str, end: str) -> str:
    """A label in quotes, which may hold any bracket, or one that ends at the first closing bracket."""
    a, b = re.escape(start), re.escape(end)
    return rf'{a}\s*"[^"]*"\s*{b}|{a}(?:(?!{b})[^"])*{b}'


def shape_pattern(shapes=SHAPES) -> str:
    return "|".join(_shape(*brackets) for brackets in shapes)


_BREAK = re.compile(r"\s*(?:<br\s*/?>|\\n|\n)\s*", re.IGNORECASE)
_STYLE_TAG = re.compile(r"</?(?:b|i|u|em|strong|code|small|sub|sup)>", re.IGNORECASE)
_ENTITY = re.compile(r"#(\d+|[A-Za-z]\w*);")  # Mermaid writes &quot; as #quot; and &#40; as #40;


def text(raw: str) -> str:
    """A label as it reads: no quotes around it, its line breaks, tags and entities resolved."""
    label = _unquoted(_unquoted(raw.strip(), '"'), "`")  # "`...`" is Markdown text
    label = _STYLE_TAG.sub("", _BREAK.sub("\n", label))
    code = _ENTITY.sub(lambda m: f"&#{m[1]};" if m[1].isdigit() else f"&{m[1]};", label)
    return html.unescape(code).strip()


_STATEMENT = re.compile(r'(?:"[^"]*"|#\w+;|[^;])+')


def statements(line: str) -> list[str]:
    """Those of one line, which `;` parts; not the one that ends an entity, `#lt;`, nor one in quotes."""
    return [part.strip() for part in _STATEMENT.findall(line) if part.strip()]


def without_end(stmt: str) -> str:
    """Without the `;` a line may end with."""
    bare = stmt.rstrip().rstrip(";").rstrip()
    return f"{bare};" if stmt[len(bare) :].startswith(";") and re.search(r"#\w+$", bare) else bare


def _unquoted(label: str, quote: str) -> str:
    return label[1:-1].strip() if len(label) > 1 and label[0] == label[-1] == quote else label


def one_line(raw: str) -> str:
    return " ".join(text(raw).split())


_LABEL = 200  # letters kept


def short_label(raw: str) -> str:
    return one_line(raw[: 2 * _LABEL])[:_LABEL]


def bare_lines(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """The numbered lines that say something, without the `;` they may end with."""
    bare = ((line, without_end(raw.strip())) for line, raw in lines)
    return [(line, stmt) for line, stmt in bare if stmt]


def is_aside(stmt: str) -> bool:
    """A comment, or a description for a screen reader: in a diagram whose other lines are free words."""
    return stmt.startswith(("%%", "accTitle", "accDescr"))


def shape_label(shape: str, shapes=SHAPES) -> str:
    start, end = next(s for s in shapes if shape.startswith(s[0]) and shape.endswith(s[1]))
    return text(shape[len(start) : -len(end)])


def card_lines(label: str) -> list[str]:
    """A label's lines as its card shows them: the title, then the lines under it."""
    lines = [part for line in label.split("\n") for part in textwrap.wrap(line, CARD_WIDTH, break_long_words=False)]
    return lines or [label]


def is_identifier(label: str) -> bool:
    return re.fullmatch(IDENT, label) is not None
