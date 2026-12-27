"""The directives and roles `rst_page` registers in docutils for one parse, and the nodes they build."""

from __future__ import annotations

import functools
import html
import itertools
import re
import time
from collections.abc import Callable

from docutils import nodes
from docutils.parsers.rst import Directive, Parser, directives
from docutils.parsers.rst.states import Inliner
from docutils.readers import standalone
from docutils.transforms import Transform
from docutils.transforms.references import Substitutions

from candide.core.rst_page import MAX_INCLUDE, MAX_LINE, MAX_TAKEN, Context, relative, resolve, title_of

_ONE_LINE = (  # autodoc and friends: one line, `*name* `argument``
    "automodule",
    "autoclass",
    "autofunction",
    "automethod",
    "autoattribute",
    "autodata",
    "autoexception",
    "currentmodule",
    "module",
)
_SIGNATURE = ("py:function", "py:class", "py:method", "py:attribute", "function", "class", "method", "attribute")
_TITLED_CONTENT = ("grid-item-card", "card", "tab-item", "dropdown")
_ONLY_CONTENT = ("only", "grid", "tab-set")  # their argument is no title: a condition, the columns
_ADMONITION_NODES = {
    "note": nodes.note,
    "tip": nodes.tip,
    "important": nodes.important,
    "warning": nodes.warning,
    "caution": nodes.caution,
    "hint": nodes.hint,
    "attention": nodes.attention,
    "danger": nodes.danger,
    "error": nodes.error,
}
_TITLED = {"admonition": nodes.admonition, "topic": nodes.topic, "sidebar": nodes.sidebar}  # their argument is a title
_TITLES = {"seealso": "See Also", "versionadded": "New in version", "versionchanged": "Changed in version", "deprecated": "Deprecated since version"}
_CODE_OPTIONS = {
    "caption": directives.unchanged,
    "linenos": directives.flag,
    "number-lines": directives.unchanged,
    "emphasize-lines": directives.unchanged,
    "line-number-start": directives.unchanged,
    "language": directives.unchanged,
    "class": directives.unchanged,
    "name": directives.unchanged,
}


_MOST_SECONDS = 5.0  # a page of 5,000 lines takes less than one
_A_NODE = 200  # characters it is worth, as memory goes


class _Bounded(Transform):
    """Refuses a page whose `|names|` stand for one another so often that replacing them would never end."""

    default_priority = Substitutions.default_priority - 1

    def apply(self) -> None:
        sizes: dict[int, int] = {}

        def size(node) -> int:
            """The characters of all that is put in `node`, and in what is put there."""
            if id(node) not in sizes:
                sizes[id(node)] = 0  # one that stands for itself: docutils refuses it
                sizes[id(node)] = sum(whole(defined(asked)) for asked in node.findall(nodes.substitution_reference))
            return sizes[id(node)]

        @functools.cache
        def length(node) -> int:
            return _A_NODE + len(node.pformat())  # an address and other words that are no text count too

        def whole(node) -> int:
            return length(node) + size(node)

        def defined(asked):
            names, name = self.document.substitution_defs, asked["refname"]
            return names.get(name) or names.get(self.document.substitution_names.get(name.lower())) or nodes.Text("")

        if size(self.document) > MAX_TAKEN:
            raise ValueError("too many substitutions")


class _Reader(standalone.Reader):
    def get_transforms(self):
        return [*super().get_transforms(), _Bounded]


def _in_time() -> Inliner:
    """What docutils takes to find the markup of a paragraph grows as the square of its length: a very long one is shown as it is
    written, and a page that takes too long in all is refused."""
    made, until = Inliner(), time.monotonic() + _MOST_SECONDS
    parse = made.parse

    def bounded(text, lineno, memo, parent):
        if time.monotonic() > until:
            raise TimeoutError("this page takes too long to read")
        return ([nodes.Text(text)], []) if len(text) > MAX_LINE else parse(text, lineno, memo, parent)

    made.parse = bounded  # a class made of docutils' does not work: it reads its patterns from its own class only
    return made


def reader() -> standalone.Reader:
    return _Reader(parser=Parser(inliner=_in_time()))


def directive_classes(ctx: Context) -> dict[str, type]:
    """The directives to register for one parse."""
    classes: dict[str, type] = {}
    for name in ("code-block", "code", "sourcecode"):
        classes[name] = _code_block()
    classes["literalinclude"] = _literalinclude(ctx)
    classes["include"] = _include(ctx)
    for name in ("toctree", "nbgallery"):
        classes[name] = _toctree(ctx)
    classes["list-table"] = _list_table()
    classes["mermaid"] = _mermaid()
    classes["highlight"] = _highlight()
    for name in _ONLY_CONTENT:
        classes[name] = _only()
    classes["raw"] = _raw()
    classes["contents"] = _contents()
    classes["math"] = _math()
    for name, node_class in _ADMONITION_NODES.items():
        classes[name] = _admonition(node_class)
    for name, node_class in _TITLED.items():
        classes[name] = _titled(node_class)
    for name in _TITLES:
        classes[name] = _titled_admonition(name)
    for name in _ONE_LINE:
        classes[name] = _one_line(name)
    for name in _SIGNATURE:
        classes[name] = _signature()
    for name in _TITLED_CONTENT:
        classes[name] = _titled_content(ctx)
    return {name: _placed(made) for name, made in classes.items()}


class _AnyOption(dict):
    """The options a directive knows, any other taken as text: docutils refuses the directive for one it does not know, and
    without any it takes the options for the end of the argument."""

    def __missing__(self, _name):
        return directives.unchanged

    def __bool__(self) -> bool:
        return True


def _placed(made: type) -> type:
    """`made`, taking any option, its first node at the line of the directive, which the preview follows."""

    class Placed(made):
        option_spec = _AnyOption(made.option_spec or {})

        def run(self):
            found = super().run()
            if found:
                found[0].line = self.lineno
            return found

    return Placed


def role_functions(ctx: Context) -> dict[str, Callable]:
    """The roles to register for one parse."""
    roles: dict[str, Callable] = {
        "doc": _doc(ctx),
        "ref": _ref(),
        "download": _download(ctx),
        "term": plain,
        "abbr": _abbr,
        "math": _math_role,
    }
    for name in ("file", "command", "kbd"):
        roles[name] = _code_role
    for name in ("guilabel", "menuselection"):
        roles[name] = _bold_role
    for name in (
        "func",
        "class",
        "meth",
        "mod",
        "attr",
        "data",
        "exc",
        "obj",
        "py:func",
        "py:class",
        "py:meth",
        "py:mod",
        "py:attr",
        "py:data",
        "py:exc",
        "py:obj",
    ):
        roles[name] = _py_role
    return roles


def _words_and_target(text: str) -> tuple[str | None, str]:
    """`words <target>` as (words, target); a bare target as (None, target)."""
    text = text.strip()
    if text.endswith(">") and " <" in text:
        words, target = text.rsplit(" <", 1)
        return words.strip(), target[:-1].strip()
    return None, text


_PAGES = (".rst", ".md", ".ipynb")  # what a page of the documentation is written in


def _page(ctx: Context, name: str) -> tuple[str | None, str | None]:
    """The file of the page `name`, which is said without its suffix, and its title."""
    if name.endswith(_PAGES):
        names = [name]
    else:
        names = [name + suffix for suffix in _PAGES]
    files = [resolve(ctx.path, each) for each in names]
    if files[0] is None:
        return None, None
    for file in files:
        text = ctx.read(file)
        if text is not None:
            return file, title_of(text) if file.endswith(".rst") else None
    return files[0], None


def _int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _directive_line(name: str, argument: str) -> nodes.paragraph:
    """A directive that could not be read, as a line of code."""
    text = f".. {name}::" + (f" {argument}" if argument else "")
    para = nodes.paragraph()
    para += nodes.literal(text, text)
    return para


def _clear_lines(node) -> None:
    """Included lines are another file's: they keep no line of this one."""
    node.line = None
    for child in node.children:
        _clear_lines(child)


# --- roles ---


def _doc(ctx: Context) -> Callable:
    def role(name, rawtext, text, lineno, inliner, options={}, content=[]):
        words, target = _words_and_target(text)
        full, title = _page(ctx, target)
        if full is None:
            return [nodes.Text(words or target)], []
        return [nodes.reference(rawtext, words or title or target.removeprefix("./"), refuri=relative(ctx.path, full))], []

    return role


def _ref() -> Callable:
    def role(name, rawtext, text, lineno, inliner, options={}, content=[]):
        words, label = _words_and_target(text)
        ref = nodes.reference(rawtext, words or label)
        ref["reflabel"] = label  # resolved by the writer, against the targets of this file
        return [ref], []

    return role


def _download(ctx: Context) -> Callable:
    def role(name, rawtext, text, lineno, inliner, options={}, content=[]):
        words, target = _words_and_target(text)
        full = resolve(ctx.path, target)
        if full is None:
            return [nodes.Text(words or target)], []
        return [nodes.reference(rawtext, words or target, refuri=relative(ctx.path, full))], []

    return role


def plain(name, rawtext, text, lineno, inliner, options={}, content=[]):
    """The role of a name nobody defines: its text."""
    return [nodes.Text(text)], []


def _abbr(name, rawtext, text, lineno, inliner, options={}, content=[]):
    found = re.match(r"^(.*?)\s*\((.+)\)$", text.strip(), re.DOTALL)
    if not found:
        return [nodes.Text(text)], []
    word, title = found[1], found[2]
    node = nodes.inline(rawtext, word)
    node["_html"] = f'<abbr title="{html.escape(title, quote=True)}">{html.escape(word)}</abbr>'
    return [node], []


def _code_role(name, rawtext, text, lineno, inliner, options={}, content=[]):
    return [nodes.literal(rawtext, text)], []


def _bold_role(name, rawtext, text, lineno, inliner, options={}, content=[]):
    return [nodes.strong(rawtext, text)], []


def _py_role(name, rawtext, text, lineno, inliner, options={}, content=[]):
    words, target = _words_and_target(text)
    if words is None:
        words = target[1:].rsplit(".", 1)[-1] if target.startswith("~") else target
    return [nodes.literal(rawtext, words)], []


def _math_role(name, rawtext, text, lineno, inliner, options={}, content=[]):
    return [nodes.math(rawtext, text)], []


# --- directives ---


def _code_block() -> type:
    class CodeBlock(Directive):
        optional_arguments = 1
        final_argument_whitespace = True
        option_spec = _CODE_OPTIONS
        has_content = True

        def run(self):
            text = "\n".join(self.content)
            if not text.strip():
                return []
            node = nodes.literal_block(text, text)
            node["language"] = self.options.get("language") or (self.arguments[0] if self.arguments else "")
            if "caption" in self.options:
                node["caption"] = self.options["caption"]
            return [node]

    return CodeBlock


def _mermaid() -> type:
    class Mermaid(Directive):
        has_content = True

        def run(self):
            text = "\n".join(self.content)
            if not text.strip():
                return []
            node = nodes.literal_block(text, text)
            node["language"] = "mermaid"
            return [node]

    return Mermaid


def _highlight() -> type:
    class Highlight(Directive):
        required_arguments = 1

        def run(self):
            node = nodes.container()
            node["_highlight"] = self.arguments[0]  # the writer picks it up where it stands
            return [node]

    return Highlight


def _only() -> type:
    class Only(Directive):
        optional_arguments = 1
        final_argument_whitespace = True
        has_content = True

        def run(self):
            node = nodes.container()
            self.state.nested_parse(self.content, self.content_offset, node)
            return [node]

    return Only


def _raw() -> type:
    class Raw(Directive):
        optional_arguments = 1
        final_argument_whitespace = True
        option_spec = {"file": directives.unchanged, "url": directives.unchanged, "encoding": directives.unchanged}
        has_content = True

        def run(self):
            return []  # raw text is for another output format, never read from the disk

    return Raw


def _contents() -> type:
    class Contents(Directive):
        optional_arguments = 1
        option_spec = {"depth": directives.unchanged, "local": directives.flag, "backlinks": directives.unchanged}

        def run(self):
            return []

    return Contents


def _math() -> type:
    class Math(Directive):
        optional_arguments = 1
        final_argument_whitespace = True
        has_content = True

        def run(self):
            text = "\n".join(([self.arguments[0]] if self.arguments else []) + list(self.content))
            if not text.strip():
                return []
            return [nodes.math_block(text, text)]

    return Math


def _admonition(node_class) -> type:
    class Admonition(Directive):
        has_content = True  # the words after its name too

        def run(self):
            node = node_class()
            self.state.nested_parse(self.content, self.content_offset, node)
            return [node]

    return Admonition


def _titled(node_class) -> type:
    class Titled(Directive):
        optional_arguments = 1
        final_argument_whitespace = True
        has_content = True

        def run(self):
            node = node_class()
            if self.arguments:
                node += nodes.title("", "", *_words(self, self.arguments[0]))
            self.state.nested_parse(self.content, self.content_offset, node)
            return [node]

    return Titled


def _titled_admonition(name: str) -> type:
    class TitledAdmonition(Directive):
        optional_arguments = 1
        final_argument_whitespace = True
        has_content = True

        def run(self):
            node = nodes.admonition()
            title = _TITLES[name] + (f" {self.arguments[0]}" if self.arguments and name != "seealso" else "")
            node += nodes.title(title, title)
            self.state.nested_parse(self.content, self.content_offset, node)
            return [node]

    return TitledAdmonition


def _one_line(name: str) -> type:
    class OneLine(Directive):
        optional_arguments = 1
        final_argument_whitespace = True
        has_content = True

        def run(self):
            para = nodes.paragraph()
            para += nodes.emphasis(name, name)
            if self.arguments:
                para += nodes.Text(" ")
                para += nodes.literal(self.arguments[0], self.arguments[0])
            out = [para]
            if self.content:
                holder = nodes.container()
                self.state.nested_parse(self.content, self.content_offset, holder)
                out.append(holder)
            return out

    return OneLine


def _signature() -> type:
    class Signature(Directive):
        optional_arguments = 1
        final_argument_whitespace = True
        has_content = True

        def run(self):
            out = []
            if self.arguments:
                strong = nodes.strong()
                strong += nodes.literal(self.arguments[0], self.arguments[0])
                para = nodes.paragraph()
                para += strong
                out.append(para)
            if self.content:
                holder = nodes.container()
                self.state.nested_parse(self.content, self.content_offset, holder)
                out.append(holder)
            return out

    return Signature


def _words(directive, text: str) -> list:
    """The nodes of a title, with its markup."""
    return directive.state.inline_text(text, directive.lineno)[0]


def _link_of(ctx: Context, options: dict) -> str | None:
    """Where a card leads, by its options."""
    link, kind = options.get("link", "").strip(), options.get("link-type", "url").strip()
    if kind == "url":
        return link or None
    full = _page(ctx, link)[0] if kind == "doc" else None
    return relative(ctx.path, full) if full is not None else None


def _titled_content(ctx: Context) -> type:
    class TitledContent(Directive):
        optional_arguments = 1
        final_argument_whitespace = True
        has_content = True

        def run(self):
            out = []
            if self.arguments:
                title, link = nodes.strong("", "", *_words(self, self.arguments[0])), _link_of(ctx, self.options)
                if link is not None:
                    title = nodes.reference("", "", title, refuri=link)
                para = nodes.paragraph()
                para += title
                out.append(para)
            holder = nodes.container()
            self.state.nested_parse(self.content, self.content_offset, holder)
            out.append(holder)
            return out

    return TitledContent


def fallback(name: str) -> type:
    """The directive of a name nobody defines: its line as code, then what is in it."""

    class Fallback(Directive):
        optional_arguments = 1
        final_argument_whitespace = True
        has_content = True

        def run(self):
            out = [_directive_line(name, self.arguments[0] if self.arguments else "")]
            if self.content:
                holder = nodes.container()
                try:
                    self.state.nested_parse(self.content, self.content_offset, holder)
                    out.append(holder)
                except Exception:
                    text = "\n".join(self.content)
                    out.append(nodes.literal_block(text, text))
            return out

    return _placed(Fallback)


def _include(ctx: Context) -> type:
    class Include(Directive):
        required_arguments = 1
        option_spec = {
            "start-line": directives.unchanged,
            "end-line": directives.unchanged,
            "literal": directives.flag,
            "encoding": directives.unchanged,
            "tab-width": directives.unchanged,
            "number-lines": directives.unchanged,
        }

        def run(self):
            target = self.arguments[0].strip()
            full = resolve(ctx.path, target)
            if full is None or full in ctx.include_stack or len(ctx.include_stack) > MAX_INCLUDE:
                return [_directive_line("include", target)]
            text = ctx.taken(full)
            if text is None:
                return [_directive_line("include", target)]
            ctx.know(text)
            lines = text.split("\n")
            lines = lines[_int(self.options.get("start-line"), 0) : _int(self.options.get("end-line"), len(lines))]  # as Python counts them
            if "start-after" in self.options:
                lines = _after(lines, self.options["start-after"])
            if "end-before" in self.options:
                lines = _before(lines, self.options["end-before"])
            if "literal" in self.options:
                joined = "\n".join(lines)
                return [nodes.literal_block(joined, joined)]
            ctx.include_stack.append(full)
            try:
                from docutils.statemachine import StringList

                holder = nodes.container()
                self.state.nested_parse(StringList(lines, source=full), 0, holder, match_titles=True)
                _clear_lines(holder)
                return [holder]
            except Exception:
                joined = "\n".join(lines)
                return [_directive_line("include", target), nodes.literal_block(joined, joined)]
            finally:
                ctx.include_stack.pop()

    return Include


def _literalinclude(ctx: Context) -> type:
    class LiteralInclude(Directive):
        required_arguments = 1
        option_spec = {
            "language": directives.unchanged,
            "lines": directives.unchanged,
            "start-after": directives.unchanged,
            "end-before": directives.unchanged,
            "caption": directives.unchanged,
            "linenos": directives.flag,
            "encoding": directives.unchanged,
        }

        def run(self):
            target = self.arguments[0].strip()
            full = resolve(ctx.path, target)
            text = ctx.taken(full) if full is not None else None
            if text is None:
                return [_directive_line("literalinclude", target)]
            lines = text.split("\n")
            if "start-after" in self.options:
                lines = _after(lines, self.options["start-after"])
            if "end-before" in self.options:
                lines = _before(lines, self.options["end-before"])
            if "lines" in self.options:
                lines = _select(lines, self.options["lines"])
            joined = "\n".join(lines)
            node = nodes.literal_block(joined, joined)
            if "language" in self.options:
                node["language"] = self.options["language"]
            if "caption" in self.options:
                node["caption"] = self.options["caption"]
            return [node]

    return LiteralInclude


def _after(lines: list[str], marker: str) -> list[str]:
    """The lines after the one holding `marker`."""
    for at, line in enumerate(lines):
        if marker in line:
            return lines[at + 1 :]
    return lines


def _before(lines: list[str], marker: str) -> list[str]:
    """The lines before the one holding `marker`."""
    for at, line in enumerate(lines):
        if marker in line:
            return lines[:at]
    return lines


def _select(lines: list[str], spec: str) -> list[str]:
    """The 1-based lines of `spec`, like '1,3-5'."""
    begun = [0] * (len(lines) + 1)  # how many ranges begin at each line, less those that end before it
    for part in spec.split(","):
        first, is_range, last = part.partition("-")
        low = max(_int(first, 1), 1)
        high = min(_int(last, len(lines)) if is_range else low, len(lines))
        if low <= high:
            begun[low - 1] += 1
            begun[high] -= 1
    return list(itertools.compress(lines, itertools.accumulate(begun)))


def _toctree(ctx: Context) -> type:
    class Toctree(Directive):
        option_spec = {
            "caption": directives.unchanged,
            "hidden": directives.flag,
            "glob": directives.flag,
            "maxdepth": directives.unchanged,
            "numbered": directives.flag,
            "titlesonly": directives.flag,
        }
        has_content = True

        def run(self):
            if "hidden" in self.options:
                return []
            out = []
            if "caption" in self.options:
                para = nodes.paragraph()
                para += nodes.strong(self.options["caption"], self.options["caption"])
                out.append(para)
            entries = [line.strip() for line in self.content if line.strip()]
            if "glob" in self.options:
                out += [nodes.paragraph(entry, entry) for entry in entries]
                return out
            items = nodes.bullet_list()
            for entry in entries:
                words, target = _words_and_target(entry)
                para = nodes.paragraph()
                if target.startswith(("https://", "http://")):
                    para += nodes.reference(entry, words or target, refuri=target)
                else:
                    full, title = _page(ctx, target)
                    if full is None:
                        para += nodes.Text(words or target)
                    else:
                        para += nodes.reference(entry, words or title or target.removeprefix("./"), refuri=relative(ctx.path, full))
                item = nodes.list_item()
                item += para
                items += item
            out.append(items)
            return out

    return Toctree


def _list_table() -> type:
    class ListTable(Directive):
        optional_arguments = 1
        final_argument_whitespace = True
        option_spec = {
            "header-rows": directives.unchanged,
            "widths": directives.unchanged,
            "class": directives.unchanged,
            "name": directives.unchanged,
            "align": directives.unchanged,
        }
        has_content = True

        def run(self):
            holder = nodes.container()
            self.state.nested_parse(self.content, self.content_offset, holder)
            table = _table_from(holder, _int(self.options.get("header-rows"), 0))
            return [table] if table is not None else []

    return ListTable


def _table_from(holder, header_rows: int):
    """A nodes.table from the bullet list a `list-table` content parses to; None when there is none."""
    bullet = next((c for c in holder.children if isinstance(c, (nodes.bullet_list, nodes.enumerated_list))), None)
    if bullet is None:
        return None
    rows = [c for c in bullet.children if isinstance(c, nodes.list_item)]
    if not rows:
        return None
    cells_of = []
    for row in rows:
        inner = next((c for c in row.children if isinstance(c, (nodes.bullet_list, nodes.enumerated_list))), None)
        cells = [c for c in (inner.children if inner is not None else [row]) if isinstance(c, nodes.list_item)]
        cells_of.append(cells)
    cols = max(len(cells) for cells in cells_of)
    table = nodes.table()
    tgroup = nodes.tgroup(cols=cols)
    table += tgroup
    for _ in range(cols):
        tgroup += nodes.colspec(colwidth=1)
    head, body = cells_of[:header_rows], cells_of[header_rows:]
    if head:
        thead = nodes.thead()
        tgroup += thead
        for cells in head:
            thead += _row(cells, cols)
    tbody = nodes.tbody()
    tgroup += tbody
    for cells in body:
        tbody += _row(cells, cols)
    return table


def _row(cells, cols: int) -> nodes.row:
    row = nodes.row()
    for at in range(cols):
        entry = nodes.entry()
        if at < len(cells):
            kids = list(cells[at].children)
            cells[at].children = []
            entry.children = kids
            for kid in kids:
                kid.parent = entry
        row += entry
    return row
