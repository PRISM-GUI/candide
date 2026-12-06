import ast
import re

from candide.core.code_model import Unavailable

_LINE_BREAK = re.compile(r"\r\n|\r|\n")
_TRAILING_NAME = re.compile(r"\w+$")


def class_bases(text: str, line: int) -> list[tuple[str, int, int]]:
    """The bases of the class statement on this 0-based line, as (name, line, character).

    The name is the last one of a dotted or subscripted base, which is what a
    language server resolves; the character is in UTF-16 units, as in LSP.
    Raises Unavailable for what cannot be read: [] always means "no bases".
    """
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError) as error:
        raise Unavailable(f"cannot parse the file: {error}") from error
    lines = _LINE_BREAK.split(text)
    header = _class_statement_at(tree, line)
    if header is None:
        return []
    if header.lineno - 1 != line:
        raise Unavailable(
            "the position is not on the first line of the class statement"
        )
    return [_base(node, lines) for node in header.bases]


def _class_statement_at(tree: ast.AST, line: int) -> ast.ClassDef | None:
    return next(
        (
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.ClassDef)
            and node.lineno - 1 <= line <= _header_last_line(node)
        ),
        None,
    )


def _header_last_line(node: ast.ClassDef) -> int:
    arguments = [*node.bases, *(keyword.value for keyword in node.keywords)]
    return max([node.lineno, *(argument.end_lineno for argument in arguments)]) - 1


def _base(node: ast.expr, lines: list[str]) -> tuple[str, int, int]:
    if isinstance(node, ast.Name):
        return node.id, node.lineno - 1, _utf16(lines[node.lineno - 1], node.col_offset)
    if isinstance(node, ast.Attribute):
        return _attribute_name(node, lines)
    if isinstance(node, ast.Subscript):
        return _base(node.value, lines)
    raise Unavailable(f"cannot read the base at line {node.lineno}")


def _attribute_name(node: ast.Attribute, lines: list[str]) -> tuple[str, int, int]:
    line = node.end_lineno - 1
    before_end = lines[line].encode()[: node.end_col_offset].decode()
    start = _TRAILING_NAME.search(before_end).start()
    return node.attr, line, _utf16_length(before_end[:start])


def _utf16(line_text: str, byte_column: int) -> int:
    return _utf16_length(line_text.encode()[:byte_column].decode())


def _utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2
