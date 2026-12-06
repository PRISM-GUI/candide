# Symbol graph: a Sourcetrail-like explorer for Candide

## Intent

Sourcetrail showed one symbol in the middle of a graph, with what uses it on one side and what it
uses on the other; clicking a box made it the centre. With agents writing much of the code, that map
matters more: the person did not write the code they now have to review and find their way in, and
the agent itself greps and guesses where a "who calls this?" answer would do.

So the graph serves two users through one data layer:

- **the person**, as a panel: a picture to review and navigate, with the code of the selected box;
- **the agent**, through Candide's MCP server: the same questions, answered as structured data.

## Goals

1. Centre on a symbol (the one under the caret, or one picked by name) and show its callers, its
   callees, its parent and child classes, and its members.
2. Click a box to make it the centre; double click (or a command) to open its code in the editor.
3. Start from "what changed": the functions and classes touched by the working tree's git diff (or a
   commit), and who calls them. This is the AI-era entry point: review what an agent just did.
4. MCP: every question is a Candide command, so it is an MCP tool for free (`core/commands.py`
   registers commands; `mcp_server.py` turns each into a tool).
5. Python (basedpyright) and C/C++ (clangd) from day one.

## Non-goals (for now)

- A full project index built up front (Sourcetrail's approach). The cache below grows toward one;
  "index everything" is a later step, not this design.
- Whole-project queries that need that index: dead code, every path from A to B.
- Editing code from the graph.
- Following symbols into the standard library or third-party code (see "Project edge").

## Anti-goals

- A graph that disagrees with the panel or with what the agent is told: one data layer, two views.
- A hang: a slow language server must never freeze the UI; boxes fill in when answers arrive.
- A hairball: a function with 200 callers must not draw 200 boxes (see "Large fan-out").

## Approaches considered

- **A. Ask the language server live.** LSP has `textDocument/prepareCallHierarchy`,
  `callHierarchy/incomingCalls` / `outgoingCalls`, and `textDocument/prepareTypeHierarchy`,
  `typeHierarchy/supertypes` / `subtypes`. No indexing, never stale, little code; no whole-project
  questions.
- **B. Index the whole project first** into a database under `.candide/`. Instant full graph and
  whole-project questions; indexing time on big C++ projects and keeping it fresh (most of
  Sourcetrail's effort).
- **C. A, keeping every answer** (chosen by the user). A cache of answers, per file version, that
  becomes a partial index as the person and the agent explore. Moving to B later is "fill in the
  rest", not a rewrite.

Drawing: the user chose to reuse PRISM's node board (the widget gallery's Nodes tab: cards, wires,
grid, pan, zoom, fit, and its tidy layout) rather than write a new graph widget, as a new read-only
`nodes::Diagram` type sharing the board's drawing and layout code.

## Design

### Data layer (Candide, `core/`)

A pure model, no UI:

- `SymbolNode`: name, kind (function, method, class, …), location (path + range), container,
  and whether it is inside the project.
- `Edge`: from, to, relation: `calls`, `inherits`, `member_of`.
- `SymbolGraph.neighbourhood(symbol) -> Neighbourhood`: the centre plus its callers, callees,
  supertypes, subtypes and members, each a list of `SymbolNode`.

The provider side extends `CodeProvider` (`core/code_model.py`) with async call-hierarchy and
type-hierarchy requests, implemented in `lsp/session.py` next to `references_async`. The LSP client
library (pygls/lsprotocol) already has the types.

**Cache.** Answers keyed by (symbol location, relation) and the document versions they depend on;
a change to a file drops the answers that came from it. In memory for this step; on disk later
(that is the road to B). `simplify:` in-memory only, upgrade by persisting under `.candide/` with
`write_atomic` once a whole-project index is wanted.

**Fallbacks when a server does not answer** (check each at implementation time):

- basedpyright may not implement type hierarchy: then supertypes come from the class statement's
  bases resolved with `definition`, subtypes are left empty and marked "not available".
- clangd answers outgoing calls only in recent versions: if it refuses, callees are marked
  "not available" rather than guessed.

A relation the server cannot answer is shown as such, never as "none".

### Project edge

A symbol whose location is outside the project folder (stdlib, site-packages, system headers, a
subproject) is a grey card that is not explored further. The person can still double click it to
read its code.

### Large fan-out

Each side shows at most N cards (proposal: 12) and a "+K more" card; clicking it lists the rest in
a filterable list (PRISM lists have filters). The MCP tools return everything, with a limit
argument.

### Entry points

- `graph.show_symbol()`: the symbol under the caret of the current editor.
- `graph.show(path, line, character)`: any position (what the agent uses).
- `graph.show_changes(ref: str = "")`: "" is the working tree versus HEAD; otherwise a commit. Each
  diff hunk maps to the innermost function or class whose range holds it (from document symbols);
  those become the centre set, drawn as one column, with their callers beside them.
- Editor context menu: "Show in symbol graph".

### MCP-facing commands (data, not pictures)

Commands return plain data (lists of dicts: name, kind, path, line, relation), so the agent gets
JSON:

- `graph.callers(path, line, character, limit=50)`
- `graph.callees(path, line, character, limit=50)`
- `graph.supertypes(...)`, `graph.subtypes(...)`, `graph.members(...)`
- `graph.changed_symbols(ref="")`: the symbols a diff touches, with their callers.

None of them is mutating. The panel commands (`graph.show*`) are the person's.

### The panel (Candide `ui/`)

A dock panel "Symbol graph": the node board on top, the selected card's code (a read-only code
view, highlighted) below or beside it. Layout is columns, from the shared tidy:

```
 callers          centre          callees
 [a()]  ──┐                  ┌──▶ [x()]
 [b()]  ──┼──▶ [ target() ] ─┼──▶ [y()]
 [+5 more]┘                  └──▶ [z()]
            parents above, children below
```

Click a card: it becomes the centre (the board glides, `request_fit`). Double click: open it in
the editor. Back / forward through the centres visited, like a browser.

### What PRISM needs: `nodes::Diagram`, a read-only sibling of `nodes::Graph`

Decided with the user: a new type, not a read-only flag on the dataflow `Graph`, and the dataflow
editor stays as it is.

1. **`nodes::Diagram`**: cards (title, subtitle, family for the colour, position) and links between
   any two cards, cycles allowed, no ports, no edit operations. Click and double-click callbacks
   give the card id. Shown by its own builder call (e.g. `vb.diagram(d)`), drawn by the board's
   code: cards, wires, grid, pan, zoom, fit, glide. Sharing that drawing code between the two
   types is part of the work (extract it, do not copy it).
2. **One tidy for both** (user's request: share the sorting and rearranging). Today's
   `nodes::tidy_layout` (`include/prism/nodes/tidy.hpp`, a layered drawing: column = longest path
   from a source, cards ordered to cross fewer wires) takes a `Graph`. Make it take plain wiring
   (node ids, sizes, edges) so `Graph` and `Diagram` both call it, and teach it cycles: reverse
   the back edges found by a depth-first search before ranking (the standard first step of a
   layered drawing), and optionally accept a pinned column for some nodes (the centre). The
   dataflow board's tidy must give the same result as today on graphs without cycles (they have
   none: `connect` refuses them); its existing tests pin that.
3. **Python bindings** for `Diagram`: add a card, link two cards, clear, tidy (glide), fit, and the
   callbacks. Candide does not compute positions itself: it builds the neighbourhood as a
   `Diagram` and calls tidy, with the centre pinned. Callers then land left of it and callees
   right of it, because a caller links into the centre and the centre links out to its callees.
   Parent and child classes use the same left-to-right direction in the first step (parent → child).
4. A gallery entry and a doc page for the diagram, per AGENTS.md.

### Testing

- Data layer against the fake LSP server in Candide's tests (extend it with call and type
  hierarchy), including a server that refuses each request.
- One real test per server, skipped when missing: basedpyright on a small Python package, clangd on a
  small C++ project (the container has both).
- The diff mapping: hunks inside a method, between two functions, a deleted function, a new file.
- PRISM: tidy on a cycle terminates and ranks it; a pinned column holds; the dataflow tidy tests
  stay green unchanged; diagram click callbacks fire; Python headless test; one pixel test.

## Calls made after the builder check (Claude's, correctable)

- **Order.** The data layer, cache, MCP commands and their tests ship first, with no board. The
  PRISM work (read-only board, Python bindings) comes next, then the panel. Candide runs against
  the PRISM builddir as today.
- **Layout.** PRISM's shared tidy places the cards (centre pinned); manual moves are kept until
  the centre changes, then tidy runs again.
- **Project edge.** In project = under the workspace root, after resolving symlinks, and not under a
  build folder (`builddir*`, the active Meson build folder) or `subprojects/`. MCP output includes
  out-of-project symbols with `"in_project": false`.
- **Diff mapping.** New-side hunk ranges, from `git diff -U0` (working tree versus HEAD, or
  `<ref>^..<ref>`). Untracked files count as new files. Only files with a language server are
  used. A deleted function is listed by name in `changed_symbols` (`"deleted": true`) and is not
  drawn.
- **Cache key.** Open documents: their version. Others: path + mtime + size. The project file
  watcher (`prism.watch`) and every save drop the answers that came from a changed file.
- **Headless MCP.** The commands run in the running Candide. A command for a file whose language
  has no server yet starts it and waits up to a timeout (proposal: 20 s), then returns
  `{"status": "unavailable", "reason": ...}`. While clangd reports background indexing, answers
  carry `"partial": true`.
- **Result shape.** Each command returns `{"status": "ok" | "unavailable", "reason": str,
  "partial": bool, "items": [...]}`, so "not available" is never confused with "none".
- **Identity.** A card is keyed by the symbol's definition location (path + selection range start).
  Several call sites from one caller to one callee make one edge, with the call sites listed on it.
  Overloads are separate cards (separate locations). Lambdas and nested functions are cards when
  the server returns them.
- **Caret on a call site.** `show_symbol` resolves through `definition` first; with several
  definitions it takes the first and says so.

## Left to the builder

The exact card look (kind icon, colour per kind), the fan-out number, how parent/child edges are
drawn, the panel's place in the default layout.
