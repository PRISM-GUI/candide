"""The docutils tree of a page turned into Markdown, its blocks keeping their source lines."""

from __future__ import annotations

import html
import re

from docutils import nodes

from candide.core.rst_page import Context, fence_for, slug

_LEAD = re.compile(r"^([ \t]*\d*)([#+\-=]|(?<=\d)[.)](?=[ \t]|$))")
_ALERTS = {  # node class -> (GitHub's alert kind, the title in bold when it has none of its own)
    nodes.note: ("NOTE", None),
    nodes.tip: ("TIP", None),
    nodes.important: ("IMPORTANT", None),
    nodes.warning: ("WARNING", None),
    nodes.caution: ("CAUTION", None),
    nodes.hint: ("TIP", "Hint"),
    nodes.attention: ("WARNING", "Attention"),
    nodes.danger: ("CAUTION", "Danger"),
    nodes.error: ("CAUTION", "Error"),
    nodes.admonition: ("NOTE", None),
    nodes.topic: ("NOTE", None),
    nodes.sidebar: ("NOTE", None),
}


def write(tree, ctx: Context) -> str:
    """The Markdown of the parsed `tree`; the blocks of the document and of its sections keep their source lines."""
    _index(tree, ctx)
    blocks: list[tuple[list[str], int | None]] = []
    _collect(tree, ctx, blocks)
    lines = _assemble(blocks)
    return "\n".join(lines) + ("\n" if lines else "")


def _index(tree, ctx: Context) -> None:
    """What the writer looks up: target names, node ids, and the footnotes in their order."""
    count = 0

    def walk(node) -> None:
        nonlocal count
        if isinstance(node, nodes.Text):
            return
        for one in node.get("ids", []):
            ctx.ids.setdefault(one, node)
        for name in node.get("names", []):  # docutils gives a target's name to the block after it
            ctx.labels.setdefault(name, node)
        if isinstance(node, nodes.footnote):
            count += 1
            ctx.footnotes[id(node)] = count
        for child in node.children:
            walk(child)

    walk(tree)


def _collect(node, ctx: Context, blocks: list) -> None:
    """The blocks of the document and of its sections, each with the line it starts at in the source."""
    for child in node.children:
        if isinstance(child, nodes.section):
            _collect(child, ctx, blocks)
        else:
            lines = _block_lines(child, ctx)
            if lines:
                blocks.append((lines, _line_of(child)))


def _line_of(node) -> int | None:
    """The line `node` starts at; docutils gives a title the line of its underline."""
    return node.line - 1 if node.line and isinstance(node, nodes.title) else node.line


def _assemble(blocks: list) -> list[str]:
    """Blocks separated by blank lines, pushed down so each starts at its source line when there is room."""
    out: list[str] = []
    for lines, source in blocks:
        if not out:
            pad = max(0, (source or 1) - 1)
        else:
            pad = max(1, source - len(out) - 1) if source else 1
        out += [""] * pad + lines
    return out


# --- text ---


def _escape(text: str) -> str:
    """Text escaped so that Markdown shows it as it is."""
    text = text.replace("\\", "\\\\")
    for mark in "`*_[]<>~":
        text = text.replace(mark, "\\" + mark)
    return text


def _escape_lead(line: str) -> str:
    """A line whose start Markdown would read as markup gets a backslash."""
    return _LEAD.sub(lambda found: found[1] + "\\" + found[2], line, count=1)


def _code_span(text: str) -> str:
    """Inline code; a longer fence, with room around it, when the text has backquotes."""
    longest = max((len(found[0]) for found in re.finditer(r"`+", text)), default=0)
    if not longest:
        return f"`{text}`"
    fence = "`" * (longest + 1)
    return f"{fence} {text} {fence}"


def _target(uri: str) -> str:
    """A link target, in <> when it has characters Markdown would misread."""
    return f"<{uri}>" if re.search(r"[\s()]", uri) else uri


def _text_of(node) -> str:
    """All the text of a node, its blocks separated by a space."""
    if isinstance(node, nodes.Text):
        return str(node)
    return " ".join(part for part in (_text_of(child) for child in node.children) if part)


# --- blocks ---


def _block_lines(node, ctx: Context) -> list[str]:
    if isinstance(node, nodes.section):
        return _children_lines(node, ctx)
    if isinstance(node, nodes.title):
        return [_title_line(node, ctx)]
    if isinstance(node, nodes.paragraph):
        return _paragraph(node, ctx)
    if isinstance(node, (nodes.bullet_list, nodes.enumerated_list)):
        return _list(node, ctx, 0)
    if isinstance(node, nodes.definition_list):
        return _definition_list(node, ctx)
    if isinstance(node, nodes.field_list):
        return _field_list(node, ctx)
    if isinstance(node, nodes.option_list):
        return _option_list(node, ctx)
    if isinstance(node, nodes.line_block):
        return _line_block(node, ctx)
    if isinstance(node, nodes.block_quote):
        return _quote(node, ctx, 1)
    if isinstance(node, nodes.doctest_block):
        return _literal(node, ctx, "python")
    if isinstance(node, nodes.literal_block):
        return _literal(node, ctx, node.get("language") or ctx.language)
    if isinstance(node, nodes.math_block):
        return ["$$", *node.astext().split("\n"), "$$"]
    if isinstance(node, nodes.table):
        return _table(node, ctx)
    if isinstance(node, nodes.footnote):
        return _footnote(node, ctx)
    if isinstance(node, nodes.citation):
        return _citation(node, ctx)
    if isinstance(node, nodes.figure):
        return _figure(node, ctx)
    if isinstance(node, nodes.image):
        return _image(node)
    if isinstance(node, nodes.reference):  # a picture that is a link
        return [_reference(node, ctx)]
    if isinstance(node, nodes.rubric):
        return [f"**{_inline_children(node, ctx)}**"]
    if isinstance(node, nodes.transition):
        return ["---"]
    if isinstance(node, (nodes.comment, nodes.target, nodes.substitution_definition, nodes.pending, nodes.raw, nodes.meta)):
        return []
    if isinstance(node, nodes.system_message):
        return _system_message(node)
    for class_, (kind, title) in _ALERTS.items():
        if isinstance(node, class_):
            return _alert(node, ctx, kind, title)
    if isinstance(node, (nodes.container, nodes.compound)):
        if node.get("_highlight") is not None:
            ctx.language = str(node["_highlight"])
            return []
        return _children_lines(node, ctx)
    if node.children:
        return _children_lines(node, ctx)
    text = node.astext().strip()
    return [_escape_lead(_escape(text))] if text else []


def _children_lines(node, ctx: Context) -> list[str]:
    out: list[str] = []
    for child in node.children:
        lines = _block_lines(child, ctx)
        if lines:
            if out:
                out.append("")
            out += lines
    return out


def _title_line(node, ctx: Context) -> str:
    text = _inline_children(node, ctx)
    parent = node.parent
    if isinstance(parent, nodes.document):
        return "# " + text
    if isinstance(parent, nodes.section):
        depth, up = 0, parent
        while up is not None:
            if isinstance(up, nodes.section):
                depth += 1
            up = up.parent
        return "#" * min(depth, 6) + " " + text
    return f"**{text}**"  # the title of an admonition, a topic, a sidebar


def _paragraph(node, ctx: Context) -> list[str]:
    text = _inline_children(node, ctx)
    return [_escape_lead(line) for line in text.split("\n")] if text.strip() else []


def _list(node, ctx: Context, indent: int) -> list[str]:
    ordered = isinstance(node, nodes.enumerated_list)
    try:
        start = int(node.get("start") or 1)
    except (TypeError, ValueError):
        start = 1
    lines: list[str] = []
    items = [c for c in node.children if isinstance(c, nodes.list_item)]
    for at, item in enumerate(items):
        marker = f"{start + at}. " if ordered else "- "
        pad = " " * (indent + len(marker))
        rendered: list[str] = []
        for child in item.children:
            if isinstance(child, (nodes.bullet_list, nodes.enumerated_list)):
                sub = _list(child, ctx, indent + len(marker))
            else:
                sub = [pad + line if line else "" for line in _block_lines(child, ctx)]
            if sub:
                if rendered:
                    rendered.append("")
                rendered += sub
        if not rendered:
            lines.append(" " * indent + marker.rstrip())
            continue
        lines.append(" " * indent + marker + rendered[0][len(pad) :])
        lines += rendered[1:]
    return lines


def _definition_list(node, ctx: Context) -> list[str]:
    lines: list[str] = []
    for item in node.children:
        terms = [_inline_children(c, ctx) for c in item.children if isinstance(c, nodes.term)]
        if terms:
            if lines:
                lines.append("")
            lines.append(_escape_lead("**" + ", ".join(terms) + "**"))
        for definition in (c for c in item.children if isinstance(c, nodes.definition)):
            body = _children_lines(definition, ctx)
            if body:
                if lines:
                    lines.append("")
                lines += body
    return lines


def _field_list(node, ctx: Context) -> list[str]:
    lines = []
    for field in (c for c in node.children if isinstance(c, nodes.field)):
        name, body = "", []
        for child in field.children:
            if isinstance(child, nodes.field_name):
                name = _inline_children(child, ctx)
            elif isinstance(child, nodes.field_body):
                body = _children_lines(child, ctx)
        lines.append(_escape_lead(f"**{name}:**" + ((" " + " ".join(body)) if body else "")))
    return lines


def _option_list(node, ctx: Context) -> list[str]:
    lines = []
    for item in (c for c in node.children if isinstance(c, nodes.option_list_item)):
        options, description = [], []
        for child in item.children:
            if isinstance(child, nodes.option_group):
                for option in (c for c in child.children if isinstance(c, nodes.option)):
                    strings = [_code_span(s.astext()) for s in option.children if isinstance(s, nodes.option_string)]
                    options.append(", ".join(strings))
            elif isinstance(child, nodes.description):
                description = _children_lines(child, ctx)
        line = ", ".join(options)
        if description:
            line += " — " + " ".join(description)
        lines.append(_escape_lead(line))
    return lines


def _line_block(node, ctx: Context) -> list[str]:
    lines = [_escape_lead(_inline_children(c, ctx)) for c in node.children if isinstance(c, nodes.line)]
    return [line + "  " for line in lines[:-1]] + lines[-1:] if lines else []


def _quote(node, ctx: Context, depth: int) -> list[str]:
    out: list[str] = []
    for child in node.children:
        sub = _quote(child, ctx, depth + 1) if isinstance(child, nodes.block_quote) else _block_lines(child, ctx)
        if sub:
            if out:
                out.append("")
            out += sub
    prefix = "> " * depth
    return [prefix + line if line else ">" * depth for line in out]


def _literal(node, ctx: Context, language: str) -> list[str]:
    text = node.astext()
    fence = fence_for(text)
    lines = []
    caption = node.get("caption")
    if caption:
        lines.append(f"**{_escape(str(caption))}**")
    lines.append(fence + language)
    lines += text.split("\n")
    lines.append(fence)
    return lines


def _system_message(node) -> list[str]:
    """The wrong part as its own text: the source docutils could not parse."""
    lines = []
    for child in node.children:
        if isinstance(child, nodes.literal_block):
            lines += [_escape_lead(_escape(line)) for line in child.astext().split("\n")]
    return lines


def _alert(node, ctx: Context, kind: str, title: str | None) -> list[str]:
    lines = [f"> [!{kind}]"]
    if title:
        lines += [f"> **{title}**", ">"]
    for line in _children_lines(node, ctx):
        lines.append("> " + line if line else ">")
    return lines


def _entries(row) -> list:
    return [c for c in row.children if isinstance(c, nodes.entry)]


def _table(node, ctx: Context) -> list[str]:
    tgroup = next((c for c in node.children if isinstance(c, nodes.tgroup)), None)
    if tgroup is None:
        return _children_lines(node, ctx)
    head, body = [], []
    for child in tgroup.children:
        if isinstance(child, nodes.thead):
            head += [r for r in child.children if isinstance(r, nodes.row)]
        elif isinstance(child, nodes.tbody):
            body += [r for r in child.children if isinstance(r, nodes.row)]
    rows = head + body
    if not rows:
        return []
    spanning = any(e.get("morerows") or e.get("morecols") for row in rows for e in _entries(row))
    if spanning:
        return _html_table(head, body)
    return _pipe_table(head, body, tgroup, ctx)


def _pipe_table(head, body, tgroup, ctx: Context) -> list[str]:
    header = head[:1] if head else body[:1]
    rest = (head[1:] if head else []) + (body if head else body[1:])
    if not header:
        return []
    aligns = [c.get("align") for c in tgroup.children if isinstance(c, nodes.colspec)]
    cols = len(_entries(header[0]))
    lines = [_row_line([_cell_text(e, ctx) for e in _entries(header[0])], cols)]
    marks = []
    for at in range(cols):
        align = aligns[at] if at < len(aligns) else None
        marks.append({"left": ":---", "right": "---:", "center": ":---:"}.get(align, "---"))
    lines.append(_row_line(marks, cols))
    for row in rest:
        lines.append(_row_line([_cell_text(e, ctx) for e in _entries(row)], cols))
    return lines


def _row_line(cells: list[str], cols: int) -> str:
    cells = cells + [""] * (cols - len(cells))
    return "| " + " | ".join(cells[:cols]) + " |"


def _cell_text(entry, ctx: Context) -> str:
    parts = []
    for child in entry.children:
        if isinstance(child, nodes.paragraph):
            parts.append(_inline_children(child, ctx))
        else:
            text = child.astext().strip()
            if text:
                parts.append(_escape(text))
    return " ".join(" ".join(parts).split()).replace("|", "\\|")


def _html_table(head, body) -> list[str]:
    lines = ["<table>"]
    for row in head:
        lines.append("<tr>" + "".join(_html_cell(e, "th") for e in _entries(row)) + "</tr>")
    for row in body:
        lines.append("<tr>" + "".join(_html_cell(e, "td") for e in _entries(row)) + "</tr>")
    lines.append("</table>")
    return lines


def _html_cell(entry, tag: str) -> str:
    attrs = ""
    for key, name in (("morecols", "colspan"), ("morerows", "rowspan")):
        try:
            span = int(entry.get(key) or 0) + 1
        except (TypeError, ValueError):
            span = 1
        if span > 1:
            attrs += f' {name}="{span}"'
    return f"<{tag}{attrs}>{html.escape(_text_of(entry))}</{tag}>"


def _footnote(node, ctx: Context) -> list[str]:
    number = ctx.footnotes.get(id(node), 1)
    inner: list[str] = []
    for child in node.children:
        if isinstance(child, nodes.label):
            continue  # the Markdown numbering replaces it
        lines = _block_lines(child, ctx)
        if lines:
            if inner:
                inner.append("")
            inner += lines
    if not inner:
        return [f"[^{number}]:"]
    return [f"[^{number}]: {inner[0]}"] + [("    " + line) if line else "" for line in inner[1:]]


def _citation(node, ctx: Context) -> list[str]:
    names = node.get("names") or []
    head = f"**{_escape(names[0])}**" if names else ""
    inner: list[str] = []
    for child in node.children:
        if isinstance(child, nodes.label):
            continue
        lines = _block_lines(child, ctx)
        if lines:
            if inner:
                inner.append("")
            inner += lines
    if inner:
        return [f"{head} {inner[0]}".strip()] + inner[1:]
    return [head] if head else []


def _figure(node, ctx: Context) -> list[str]:
    lines: list[str] = []
    for child in node.children:
        if isinstance(child, nodes.image):
            lines += _image(child)
        elif isinstance(child, nodes.caption):
            text = " ".join(_inline_children(child, ctx).split())
            if text.strip():
                if lines:
                    lines.append("")
                lines.append(f"*{text}*")
        else:
            sub = _block_lines(child, ctx)
            if sub:
                if lines:
                    lines.append("")
                lines += sub
    return lines


def _image(node) -> list[str]:
    uri = str(node.get("uri") or "")
    alt = str(node.get("alt") or "")
    width = node.get("width")
    if width:
        return [f'<img src="{html.escape(uri, quote=True)}" alt="{html.escape(alt, quote=True)}" width="{html.escape(str(width), quote=True)}">']
    return [f"![{_escape(alt)}]({_target(uri)})"]


# --- inline ---


def _inline_children(node, ctx: Context) -> str:
    return "".join(_inline(child, ctx) for child in node.children)


def _inline(node, ctx: Context) -> str:
    if isinstance(node, nodes.Text):
        return _escape(str(node))
    if isinstance(node, nodes.emphasis):
        return "*" + _inline_children(node, ctx) + "*"
    if isinstance(node, nodes.strong):
        return "**" + _inline_children(node, ctx) + "**"
    if isinstance(node, nodes.literal):
        return _code_span(node.astext())
    if isinstance(node, nodes.title_reference):
        return "*" + _inline_children(node, ctx) + "*"
    if isinstance(node, nodes.reference):
        return _reference(node, ctx)
    if isinstance(node, nodes.math):
        return "$" + node.astext() + "$"
    if isinstance(node, nodes.superscript):
        return "<sup>" + _inline_children(node, ctx) + "</sup>"
    if isinstance(node, nodes.subscript):
        return "<sub>" + _inline_children(node, ctx) + "</sub>"
    if isinstance(node, nodes.footnote_reference):
        return _footnote_ref(node, ctx)
    if isinstance(node, nodes.citation_reference):
        return _citation_ref(node, ctx)
    if isinstance(node, nodes.image):
        return _image(node)[0]
    if isinstance(node, nodes.problematic):
        return _escape(node.astext())
    if isinstance(node, (nodes.target, nodes.comment, nodes.raw)):
        return ""
    if isinstance(node, nodes.substitution_reference):
        return _escape(node.astext())
    if isinstance(node, nodes.inline):
        raw = node.get("_html")
        if raw:
            return str(raw)
        return _inline_children(node, ctx)
    return _escape(node.astext())


def _reference(node, ctx: Context) -> str:
    words = _inline_children(node, ctx) or _escape(node.astext())
    label = node.get("reflabel")
    if label is not None:
        target = ctx.labels.get(nodes.fully_normalize_name(str(label)))
        if target is None:
            return words
        title = _title_in(target)
        if title is not None and words == _escape(str(label)):
            words = _inline_children(title, ctx)  # as Sphinx names a section nobody named
        return f"[{words}](#{_fragment(target, ctx)})"
    uri = node.get("refuri")
    if uri:
        return f"[{words}]({_target(str(uri))})"
    refid = node.get("refid")
    if refid and str(refid) in ctx.ids:
        return f"[{words}](#{_fragment(ctx.ids[str(refid)], ctx)})"
    return words  # a link to nothing: its words


def _fragment(node, ctx: Context) -> str:
    """Where a link into this file goes: the heading's name when the target sits at one, else its line."""
    section = node if isinstance(node, nodes.section) else _section_of(node)
    if section is not None:
        title = _title_in(section)
        if title is not None and (node is section or (node.line or 0) <= (title.line or 0)):
            return slug(title.astext())
    return f"L{node.line or 1}"


def _title_in(node):
    return next((c for c in node.children if isinstance(c, nodes.title)), None)


def _section_of(node):
    parent = node.parent
    while parent is not None:
        if isinstance(parent, nodes.section):
            return parent
        parent = parent.parent
    return None


def _footnote_ref(node, ctx: Context) -> str:
    refid = node.get("refid")
    target = ctx.ids.get(str(refid)) if refid else None
    number = ctx.footnotes.get(id(target)) if target is not None else None
    return f"[^{number}]" if number is not None else _escape(node.astext())


def _citation_ref(node, ctx: Context) -> str:
    refid = node.get("refid")
    target = ctx.ids.get(str(refid)) if refid else None
    if isinstance(target, nodes.citation):
        names = target.get("names") or []
        if names:
            return f"\\[{_escape(names[0])}\\]"
    return _escape(node.astext())
