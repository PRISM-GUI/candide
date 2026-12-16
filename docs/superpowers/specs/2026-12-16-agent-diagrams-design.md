# Diagrams drawn by agents, linked to code

## Why

Candide is for exploring and understanding code bases, including large ones written by AI that
nobody holds in their head. Explaining a design in prose can't be checked: you cannot tell whether
the agent describes the code or what it meant to write. A diagram whose boxes and arrows are
anchored to real symbols can be checked by the IDE. Then the diagram becomes something to discuss
with the agent and to move through: from a box to its code, from code back to the picture.

This is the first of several projects (user's order, 2026-12-16):

1. **This one:** diagrams drawn by agents (flowcharts, class diagrams), linked to code and checked.
2. Sequence diagrams: a lifeline layout in PRISM, drawn by agents.
3. Sequence diagrams recorded from a real run (debugger, PRISM tracer).
4. Sequence diagrams guessed from the call hierarchy.

Later, a zoomable map (folders, then groups, then files) as another projection of the same data.
Candide's principle stays: several views of one data layer, for the human (panels) and the agent
(MCP) alike.

## Goals

- An agent writes a diagram as Mermaid text and Candide shows it in the Symbol graph panel, drawn
  by PRISM's diagram widget, not by Mermaid.
- Boxes carry anchors to code. Candide resolves each anchor through the language servers. A
  double click on a box opens its code.
- Candide checks the diagram against the code: a box whose anchor resolves to nothing is shown
  broken, and an arrow with no real use, call or inheritance behind it is shown unconfirmed.
- The tool's reply lists what failed, so the agent can correct its own diagram.
- The user selects a box or an arrow, and the agent can read that selection (with its anchor and
  location) through a tool, to discuss it.
- A diagram can be a file in the repo (`.mmd`, or a ` ```mermaid ` block in Markdown) and Candide
  shows it from there too, so diagrams can last as design documents.

## Non-goals

- Sequence diagrams (project 2).
- Editing diagrams by hand in Candide (moving cards is fine, as on the board today; the text is
  the source).
- Mermaid's full grammar. A documented subset; anything outside it is an error naming the line.
- Rendering with Mermaid or a browser.

## Anti-goals

- **Ugly diagrams.** The user finds Mermaid's rendering ugly. The look is PRISM's: the same cards,
  wires and tidy layout as the symbol graph and module map, the modern theme.
- **A diagram that silently lies.** An anchor that does not resolve or an arrow without a real
  relation must never look the same as a checked one.
- Blocking the UI while anchors resolve: language servers can take a minute to index (clangd on
  PRISM ~70 s). The diagram shows at once; checks fill in as answers arrive, and partial answers
  say so (as the symbol graph does).

## Approaches considered

- **A. A Mermaid subset drawn by PRISM (chosen).** Agents write it fluently; the file is readable,
  lives in `docs/`, and GitHub shows it too. Cost: a small parser and clear errors.
- B. A structured MCP tool call (nodes, edges, anchors as JSON). Strict, no parser, but nothing to
  keep in the repo, and agents write big JSON graphs less reliably.
- C. Both, with import/export. Two formats to keep in step.

The user picked A.

## The subset

Flowcharts:

```
flowchart LR            (also graph; TD/TB/LR/RL/BT)
  A[Label]  B(Label)  C{Label}  D((Label))   shapes are accepted; the card looks the same
  A --> B               A -- label --> B      A -->|label| B
  A -.-> B              dotted: "maybe / indirect"
  A ==> B               thick
  subgraph Name [Title] ... end              nested allowed
  click A "src/core/field.hpp#Field"         the anchor
```

Class diagrams:

```
classDiagram
  class Field { +value() T  -subscribers_ }   members become lines in the card
  Base <|-- Derived      extends
  A *-- B   A o-- B      owns / has
  A --> B   A ..> B      uses / depends
  A : +method()          a member line, outside the block
  click Field "include/prism/core/field.hpp#Field"
```

Every arrow is its own: `A --> B`, `A -.-> B` and `B --> A` are three arrows, each with its own
label, style, check and selection. An arrow is identified by its Mermaid id pair plus its order
in the text. (Claude's call.)

A box with no `click` whose label is not a bare identifier (`Parse input`) is **unanchored**: a
neutral look, not broken, and its arrows are not checked. (Claude's call: otherwise most
flowcharts would show all red.)

Comments (`%%`) are ignored. `style`, `classDef` and themes are ignored without an error (the
look is ours). Anything else is an error with its line number.

**Anchors.** `click Id "path#symbol"`, the form Mermaid accepts as a link, so on GitHub the box
opens the file. `path` is relative to the workspace. `symbol` is a name as the language server's
document symbols give it (`Field`, `Field.observe`, `prism::core::Field`); `path` alone anchors
the whole file; `#symbol` alone is searched with workspace symbols. A class diagram's class with
no `click` is looked up by its name with workspace symbols, as is a flowchart box whose label is
a bare identifier.

## Checking

1. **Boxes:** the anchor resolves to one symbol (ok), none (broken), or several (ambiguous: the
   first is used, the reply lists the others).
2. **Arrows**, between two resolved boxes, by kind:
   - flowchart `-->`, `==>`, labelled or not, and class `-->`, `..>`: some reference to the
     target's symbol inside the source's range (references request), or for two files an
     import/include (core/imports.py, as the module map does).
   - `<|--`: the type hierarchy (supertypes). basedpyright has none: Python falls back to
     reading the class's bases from its document symbol's text (`class B(A):`).
   - `*--`, `o--`: a reference to the target inside the source's range.
   - `-.->`: not checked (the author marks it indirect).
3. Ranges (Claude's calls): a class's range is its whole body, so a reference in any member
   counts; a member's range is its own body; a file anchor's range is the whole file. In C++ a
   class or function declared in a header also counts the references in its definitions (the
   definition request), so a use in the `.cpp` confirms an arrow from the header's symbol.
4. Results: confirmed, unconfirmed (no relation found), or unknown: a server did not answer or
   answered partially, or a box sits in a file with no language server (Markdown, TOML, a
   language with none running). Answers are cached as the symbol graph's are; any edit clears
   them, as there.

## The look

The diagram is a PRISM `nodes::Diagram` in the Symbol graph panel, laid out by tidy. Card title:
the label; subtitle: the anchor's `file:line`; body: class members. Broken boxes and unconfirmed
arrows have their own look (e.g. a red-tinted header, a dashed wire with a "?" badge); unknown
ones a muted look. Subgraphs are a titled frame around their cards. Arrow labels sit on the wire.
Direction (LR/TD) picks the layout's direction.

**PRISM needs** (its own commits, tested there first, in the widget gallery):
- links as records: several per card pair, each with its own label, style, head and state; a
  link has an id (`LinkId`), which `link()` returns;
- link labels;
- link styles: solid, dashed, thick; arrowheads: open (uses), hollow triangle (extends),
  diamonds (owns/has);
- groups: a frame with a title around a set of cards, nested, kept together by tidy;
- card body lines (a class's members);
- a card's and a link's state colour (ok / broken / unknown);
- link selection: `on_link_click(LinkId)`, so an arrow can be selected;
- a top-to-bottom direction for tidy (today it lays out left to right only): a transpose.

Groups in tidy (Claude's call): each subgraph is laid out as a unit, innermost first, then the
units with the loose cards, with no crossing minimisation across groups. Mark it `simplify:` with
the upgrade path (a real compound-graph layout) if a screenshot shows it is not good enough. The
look is judged on screenshots before the Candide part starts.

## Commands (the panel's and the agent's)

- `diagram.show(source: str) -> report`: parses, shows in the panel, starts the checks; returns
  `{errors: [{line, message}], boxes: n, arrows: n}` at once.
- `diagram.check(wait_seconds: float = 0) -> report`: the current diagram's check results, after
  waiting up to `wait_seconds` for the checks to finish:
  `{broken: [...], ambiguous: [...], unconfirmed: [...], unknown: [...], partial: bool}`, each with
  its Mermaid id and line.
- `diagram.show_file(path: str, index: int = 0)`: a `.mmd` file, or the `index`-th mermaid block
  of a Markdown file.
- `diagram.selection() -> {kind: box|arrow|none, id, label, anchor, path, line, check}`: what the
  user selected, for the agent.
- Opening a `.mmd` file in Candide, or "Show diagram" on a mermaid block in a Markdown editor
  (context menu), does `show_file`.

The panel keeps its back/forward history; a diagram is one more kind of view in it, like the
module map: showing one replaces the panel's current view, and back returns to the symbol graph.
Back to a diagram re-parses its source; the checks come from the cache. The selection is kept by
Mermaid id across a re-show, so it survives the agent correcting the diagram. An open `.mmd` file
is re-shown on save, not on every keystroke. (Claude's calls.)

## Constraints

- Candide's rules: plain data in `core/`, threads and the UI in plugins and panels; observers fire
  on worker threads; every command is an MCP tool automatically.
- Language servers: test every LSP-dependent behaviour against the real servers (basedpyright,
  clangd) once, end to end — the fake server hid real failures twice in the symbol graph.
- No new dependency: the parser is ours (the subset is small).
- Builds and tests on Coder, one at a time.

## Left to the builder

Parser structure, the cache's shape, exact colours (from the theme), how "wait" is offered, the
names of internal types.
