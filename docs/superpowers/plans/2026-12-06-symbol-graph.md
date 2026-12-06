# Symbol graph Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Sourcetrail-like symbol explorer in Candide: one data layer answering "who calls / what
calls / parents / children / members" from the language servers, exposed as MCP commands and drawn
as a panel on a new read-only PRISM `nodes::Diagram`.

**Architecture:** PRISM first (shared tidy, `Diagram`, Python bindings), then Candide: LSP
requests, a cached pure data layer, diff-to-symbols, commands (MCP for free), the panel. Data and
commands do not depend on the PRISM work; only the panel does.

**Tech Stack:** C++26 PRISM (doctest, meson), nanobind bindings, Python 3 Candide (pygls/lsprotocol,
pytest), basedpyright and clangd.

**Spec:** /home/jeandet/Documents/prog/candide/docs/superpowers/specs/2026-12-06-symbol-graph-design.md

## Global Constraints

- Two repos: PRISM `/home/jeandet/Documents/prog/PRSIM` (tasks 1-3), Candide
  `/home/jeandet/Documents/prog/candide` (tasks 4-8). Work on `main`. Do NOT push.
- Commit with explicit pathspecs. Never `git stash`, `git checkout <file>`, `git reset`,
  `git add -A`, `git commit -a`, never `rsync --delete`. Leave PRISM's untracked uv.lock alone.
- Commits end with a blank line and `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- Tests first; watch each fail before the code; say so per test in the report.
- Laptop container, ONE foreground build/test command at a time, never backgrounded (no
  run_in_background, no `&`, no nohup), no polling or wait loops, leave nothing running, Bash timeout
  600000. Ignore the "squashfs-root" line. Candide tests use PRISM's builddir: never run a Candide
  test while a PRISM build runs.
- PRISM commands: `cd /home/jeandet/Documents/prog/PRSIM && rsync -az --exclude 'builddir*/' --exclude '.venv/' --exclude 'subprojects/ycpp/' --exclude .git/ --exclude '.superpowers/' ./ pc-p-jeandet:prism-box/PRSIM/ && ssh pc-p-jeandet 'podman exec -w /home/coder/PRSIM prism-build bash -lc "ninja -C builddir 2>&1 | grep -E \"error|FAILED\" | head -30; ninja -C builddir 2>&1 | tail -1"'`;
  one test `... bash -lc "meson test -C builddir <name> 2>&1 | tail -5"`; Python
  `... bash -lc "PYTHONPATH=builddir/python timeout 300 python3 -m pytest -q -p no:cacheprovider python/tests -k <filter> 2>&1 | tail -5"`;
  end of a PRISM task: full `meson test -C builddir 2>&1 | grep -E \"^(Ok|Fail)\"` (Fail 0), full
  Python suite, `cd builddir && python3 ~/syncheck.py <each changed .cpp>` (header-only change: a
  test .cpp including it and python/src/prism_ext.cpp). Rsync keeps mtimes: if ninja says no work
  after a change, `touch` the changed sources in the container.
- Candide commands: `cd /home/jeandet/Documents/prog/candide && rsync -az --exclude '.venv/' --exclude .git/ --exclude '.superpowers/' --exclude '__pycache__/' ./ pc-p-jeandet:prism-box/candide/ && ssh pc-p-jeandet 'podman exec -w /home/coder/candide prism-build bash -lc "PYTHONPATH=~/PRSIM/builddir/python:src timeout 900 .cvenv/bin/python -m pytest -q -p no:cacheprovider tests -k <filter> 2>&1 | tail -5"'`;
  end of a Candide task: the full suite to a file (`> /tmp/full.log 2>&1; echo exit=$?; tail -3 /tmp/full.log`),
  seen on the final code (was 1131 passed).
- Project files under `.candide/` are read only through `core/files.py` `read_json` and written
  only with `write_atomic` (this plan writes none).
- PRISM conventions (AGENTS.md): non-template code in `src/`, no mutable `inline` header
  variables, `simplify:` comments on deliberate cuts, a new widget gets a doc page and a gallery
  entry, a pixel test shown failing with the bug reintroduced.
- Command result shape (spec): `{"status": "ok" | "unavailable", "reason": str, "partial": bool,
  "items": [...]}`; an item is `{"name", "kind", "path", "line", "character", "in_project",
  "relation"}` (+ `"call_sites"` for calls, `"deleted"` in `changed_symbols`).
- Fan-out shown in the panel: at most 12 cards per side, then a "+K more" card.
- Language server wait for a headless command: 20 s, then `unavailable`.

## Review Focus

1. Recursion: a function calling itself (a self-link) and two functions calling each other. Expect
   the graph to draw them and the tidy to terminate. Tests in Task 1 and Task 5.
2. The caret on whitespace, a comment, or a keyword (no symbol). Expect a status message, no empty
   graph, and `unavailable` with a reason from the command. Test in Task 7.
3. A file edited between the request and the answer. Expect the stale answer dropped by the cache,
   not shown. Test in Task 5.
4. The language server crashing or refusing mid-request. Expect `unavailable`, never "none", and
   the panel staying usable. Tests in Task 4 and Task 8.
5. A symbol with hundreds of callers. Expect 12 cards and "+K more" in the panel; the command
   honours `limit` and says how many it cut (`"total"`). Tests in Task 7 and Task 8.

---

### Task 1 (PRISM): one tidy for graphs and diagrams, with cycles and pinned columns

**Files:**
- Modify: `include/prism/nodes/tidy.hpp`, `src/nodes/tidy.cpp`
- Test: the existing tidy tests (grep `tidy_layout` in `tests/`) plus new cases there

**Interfaces:**
- Produces:
  ```cpp
  namespace prism::nodes {
  struct TidyLink { NodeId from, to; };
  struct TidyInput {
      std::vector<NodeId> nodes;                 // drawing order of unwired nodes follows this
      std::vector<TidyLink> links;               // any direction, cycles and self-links allowed
      std::map<NodeId, core::Size> sizes;        // missing = a point
      std::map<NodeId, int> pinned_column;       // column relative to the others, see below
  };
  std::map<NodeId, core::Point> tidy_layout(const TidyInput&, TidySpacing = {});
  std::map<NodeId, core::Point> tidy_layout(const Graph&, const std::map<NodeId, core::Size>&, TidySpacing = {}); // unchanged signature, now builds a TidyInput and forwards
  }
  ```
- Rules: self-links are ignored. Cycles are broken before ranking by reversing the back edges of a
  depth-first search started from the nodes in `nodes` order (deterministic). A pinned node's
  column is fixed; the others rank by longest path as today, relative to it (a node linking into the
  pinned one lands left of it, one it links to lands right). Positions are shifted as today so the
  bounding box starts where the cards' did.

- [ ] **Step 1: Write failing tests:** `tidy of a cycle terminates and puts a before b` (a→b, b→a,
  nodes {a,b}: x(a) < x(b)); `a self-link does not move the node` (same result with and without
  a→a); `a pinned centre has its callers left and callees right` (c1→m, c2→m, m→d, pinned m:
  x(c1)=x(c2) < x(m) < x(d)); `a mutual pair around a pinned centre stays finite` (m→x, x→m, pinned
  m). Existing tidy tests stay unchanged.
- [ ] **Step 2: Run the tidy test binary; expect compile failure (no `TidyInput`).**
- [ ] **Step 3: Implement.** Refactor `tidy_detail::read` to read a `TidyInput`; the `Graph`
  overload builds one from `graph.nodes()` and `graph.edges()`.
- [ ] **Step 4: Run the tidy tests (new and old green), then the PRISM end-of-task checks.**
- [ ] **Step 5: Commit** `feat(nodes): one tidy for any wiring — cycles, self-links, a pinned column`.

### Task 2 (PRISM): `nodes::Diagram`, a read-only board

**Files:**
- Create: `include/prism/nodes/diagram.hpp`, `src/nodes/diagram.cpp`, `doc/widgets/data/diagram.md`
- Modify: the node board sources (`include/prism/app/node_board.hpp`, `src/app/node_board*.cpp`,
  `src/app/node_board_parts.hpp`) to share their drawing; `include/prism/app/view_builder.hpp`
  (`vb.diagram`); `examples/widget_gallery/nodes_tab.*` (a diagram beside the board, or a catalog
  entry); `doc/index.md` or the widgets index
- Test: `tests/test_diagram.cpp` (register in `tests/meson.build` headless map), one case in
  `tests/test_pixels.cpp`

**Interfaces:**
- Consumes: Task 1 `TidyInput`, `tidy_layout(const TidyInput&, TidySpacing)`.
- Produces:
  ```cpp
  namespace prism::nodes {
  using CardId = std::uint32_t;
  struct CardOptions { std::string title; std::string subtitle; std::string family; core::Point at{}; };
  class Diagram {
  public:
      CardId add(CardOptions);
      void link(CardId from, CardId to);         // many links into one card; cycles allowed; a self-link is kept but not drawn
      void clear();
      std::vector<CardId> cards() const;
      const CardOptions& card(CardId) const;
      void tidy(std::map<CardId, int> pinned_column = {});   // glides cards to tidy_layout's places
      void request_fit();
      std::function<void(CardId)> on_click, on_activate;     // activate = double click or Enter
  };
  }
  // ViewBuilder: void diagram(nodes::Diagram&);
  ```
  No remove, no wire dragging, no palette, no ports API. Cards may be moved by hand (moves kept
  until the next `tidy`). Pan, zoom, fit, grid, glide and the family colours come from the board.
- Sharing: extract what the board and the diagram both need (view state: pan, zoom, fit, glide;
  card painting; wire painting from a card's right edge to another's left edge) into code both
  call. Do not copy it. A wire into a card with many incoming links ends on the card's left edge,
  spread or at one point: implementer's call, said in the report. The dataflow board must behave
  exactly as before: its tests are unchanged and green.

- [ ] **Step 1: Write failing tests** in `tests/test_diagram.cpp`: two cards linked both ways
  build and lay out (no refusal); three callers into one card all draw a wire (DrawList has 3
  wire paths); a click on a card calls `on_click` with its id, a double click calls `on_activate`;
  `tidy({{m,0}})` puts a caller left of m; `clear()` empties it and the board redraws empty;
  pressing Delete on a selected card removes nothing.
- [ ] **Step 2: Run; expect compile failure.**
- [ ] **Step 3: Implement** the shared extraction, then `Diagram` and `vb.diagram`.
- [ ] **Step 4: Pixel test** in `tests/test_pixels.cpp`: a diagram with two linked cards paints the
  wire between them (pixels of the wire colour between the cards); show it failing with the wire
  painting skipped, then restore.
- [ ] **Step 5: Docs and gallery:** `doc/widgets/data/diagram.md` with a complete example (a call
  graph of four functions, one recursion); a diagram in the gallery's Nodes tab.
- [ ] **Step 6: Run the new tests, then the PRISM end-of-task checks**.
- [ ] **Step 7: Commit** `feat(nodes): Diagram — a read-only board of cards and links`.

### Task 3 (PRISM): Python bindings for `Diagram`

**Files:**
- Modify: `python/src/prism_ext.cpp` and the closest binding header (`python/src/tree_table.hpp` is
  the model for a bound data widget), `python/src/py_view.hpp` (`vb.diagram`), `python/prism/__init__.py`
  if handles are wrapped there; `doc/integrations/python-reference.md`
- Test: `python/tests/test_diagram.py`

**Interfaces:**
- Produces (Python):
  ```python
  d = prism.Diagram()
  a = d.add(title="f", subtitle="mod.py:12", family="function")   # -> int card id
  d.link(a, b); d.clear(); d.cards() -> list[int]
  d.tidy(pinned={a: 0}); d.fit()
  d.on_click(callback)      # callback(card_id: int); same for d.on_activate(callback)
  vb.diagram(d)
  ```
  Calls are thread-safe like the other handles (posted to the logic thread); callbacks run with
  the GIL taken, like other observers.
- [ ] **Step 1: Write failing tests** (headless): add/link/cards round-trip; `tidy(pinned=…)` then
  the laid-out x of a caller < the centre (use `prism._laid_out`); a simulated click calls
  `on_click` with the id; a callback raising does not crash the app.
- [ ] **Step 2: Run; expect AttributeError.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the Python tests, then the PRISM end-of-task checks.**
- [ ] **Step 5: Commit** `feat(python): Diagram bindings`.

### Task 4 (Candide): call and type hierarchy from the language servers

**Files:**
- Modify: `src/candide/core/code_model.py` (`CodeProvider` protocol, `CodeModel` forwarding),
  `src/candide/lsp/session.py` (requests, `_initialize_params` client capabilities)
- Test: `tests/lsp/test_session.py` (extend the fixed fake server), `tests/core/test_code_model.py`

**Interfaces:**
- Produces (in `core/code_model.py`):
  ```python
  @dataclass(frozen=True)
  class HierarchyItem:
      name: str; kind: str; location: Location   # selection range, like Symbol.location
      detail: str = ""
  @dataclass(frozen=True)
  class Call:
      item: HierarchyItem
      sites: tuple[Range, ...]                    # call sites, in the caller's file (incoming) or the centre's (outgoing)
  class Unavailable(Exception): ...               # the server refused or does not support the request; message = reason
  # CodeProvider and CodeModel gain:
  def incoming_calls_async(self, loc: Location) -> Future[list[Call]]
  def outgoing_calls_async(self, loc: Location) -> Future[list[Call]]
  def supertypes_async(self, loc: Location) -> Future[list[HierarchyItem]]
  def subtypes_async(self, loc: Location) -> Future[list[HierarchyItem]]
  ```
  Each prepares the hierarchy at `loc` then asks the relation; no item at `loc` gives `[]`. A
  server without the capability (from `initialize`'s result), an error reply, or a stopped
  session sets `Unavailable(reason)` on the future, never `[]` (use `_request_async(errors=...)`).
  `CodeModel` with no provider for the language: `Unavailable("no language server for …")`.
- [ ] **Step 1: Write failing tests** against the fake server: incoming/outgoing return the fixed
  items with their sites; supertypes/subtypes likewise; a server without `callHierarchyProvider`
  gives `Unavailable`; an error reply gives `Unavailable` with the server's message; a stopped
  session gives `Unavailable`. Real-server tests (skipped when missing): basedpyright on a small
  package (`b()` calls `a()`: incoming of a = [b]); clangd on `tests/fixtures/c_project` (or a new
  tiny C++ fixture with a base class: subtypes of the base). Note in the report what basedpyright
  answers for type hierarchy and what clangd answers for outgoing calls.
- [ ] **Step 2: Run** `-k "session or code_model"`; expect failures.
- [ ] **Step 3: Implement.** If basedpyright has no type hierarchy, supertypes fall back to the
  class statement's bases resolved with `definition_async` (subtypes stay `Unavailable`).
- [ ] **Step 4: Run the tests, then the Candide full suite.**
- [ ] **Step 5: Commit** `feat(lsp): call and type hierarchy`.

### Task 5 (Candide): the symbol graph data layer and its cache

**Files:**
- Create: `src/candide/core/symbol_graph.py`
- Test: `tests/core/test_symbol_graph.py`

**Interfaces:**
- Consumes: Task 4 `HierarchyItem`, `Call`, `Unavailable`, the four `*_async` on `CodeModel`;
  `CodeModel.document_symbols_async(path)` for members.
- Produces:
  ```python
  RELATIONS = ("callers", "callees", "supertypes", "subtypes", "members")
  @dataclass(frozen=True)
  class SymbolNode:
      name: str; kind: str; location: Location; in_project: bool; detail: str = ""
  @dataclass(frozen=True)
  class Related:
      node: SymbolNode; sites: tuple[Range, ...] = ()
  @dataclass(frozen=True)
  class Answer:
      status: str                 # "ok" | "unavailable"
      reason: str = ""
      partial: bool = False
      items: tuple[Related, ...] = ()
      recursive: bool = False     # the centre calls itself (callers/callees only)
  class SymbolGraph:
      def __init__(self, code: CodeModel, root: pathlib.Path, build_dirs: Callable[[], list[pathlib.Path]], stamp: Callable[[str], object]): ...
      def related_async(self, loc: Location, relation: str) -> Future[Answer]
      def in_project(self, path: str) -> bool
      def forget(self, path: str) -> None        # drop answers that came from or point into `path`
  def answer_to_dict(answer: Answer, limit: int) -> dict   # the command result shape, with "total"
  ```
  `in_project`: under `root` after `resolve()`, not under any `build_dirs()` nor `root/"subprojects"`.
  A self-reference (an item at the centre's own location) is dropped from callers/callees and sets
  `recursive=True`.
  Cache key `(path, range start, relation)`, stored with `stamp(path)` of the centre's file and of
  every item's file; a lookup whose stamps differ is a miss. `stamp` is the open document's version
  or `(mtime, size)` (Task 7 wires it). Members come from `document_symbols` whose `container` is the
  class name and which lie inside the class range.
- [ ] **Step 1: Write failing tests** with a fake `CodeModel` (plain object returning resolved
  futures): callers mapped with `in_project` (a site-packages path is False, `builddir/x.c` False,
  `subprojects/y` False); an `Unavailable` becomes `status="unavailable"` with the reason; a second
  ask is served from the cache (fake counts calls); a changed stamp is a miss; `forget(path)` drops;
  recursion: `f` calling `f` gives `recursive=True` and no self item; mutual `f`↔`g` both appear;
  `answer_to_dict(…, limit=2)` of 5 items has 2 items and `total=5`; a stamp changing while the
  request is in flight drops that answer instead of caching it (Review Focus 3).
- [ ] **Step 2: Run** `-k symbol_graph`; expect ImportError.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests, then the Candide full suite.**
- [ ] **Step 5: Commit** `feat(core): symbol graph data layer with a per-file cache`.

### Task 6 (Candide): the symbols a diff touches

**Files:**
- Create: `src/candide/core/changed_symbols.py`
- Modify: `src/candide/plugins/git.py` (a `changed_ranges(ref: str = "")` method next to `diff`)
- Test: `tests/core/test_changed_symbols.py`, `tests/plugins/test_git.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class Hunk:
      path: str; new_start: int; new_count: int; old_start: int; old_count: int   # 0-based lines
  def parse_hunks(diff_text: str) -> list[Hunk]                  # from `git diff -U0` output
  # Git: def changed_ranges(self, ref: str = "") -> list[Hunk]   # "" = working tree vs HEAD plus untracked files as whole-file adds; else "<ref>^..<ref>"
  @dataclass(frozen=True)
  class Changed:
      symbol: Symbol | None; path: str; deleted: bool; name: str
  def symbols_touched(hunks: list[Hunk], symbols_of: Callable[[str], list[Symbol]], old_names: Callable[[Hunk], list[str]]) -> list[Changed]
  ```
  A hunk maps to the innermost symbol (function, method, class) whose range holds a changed new-side
  line; a pure deletion (`new_count == 0`) whose old-side lines held a whole definition gives
  `Changed(symbol=None, deleted=True, name=...)` (names from `old_names`, which reads the old text
  with `git show`). Duplicates collapse. Only paths whose language has a server are kept (caller's
  filter).
- [ ] **Step 1: Write failing tests:** `parse_hunks` on a fixed diff (two files, a pure add, a pure
  delete); a change inside a method maps to the method, not the class; a change between two
  functions maps to none; a new file maps to all its top-level symbols; a deleted function is
  `deleted=True` with its name; `changed_ranges` on a temp git repo (working tree, untracked file,
  one commit ref).
- [ ] **Step 2: Run** `-k "changed or git"`; expect failures.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests, then the Candide full suite.**
- [ ] **Step 5: Commit** `feat(core): the symbols a diff touches`.

### Task 7 (Candide): graph commands (MCP tools)

**Files:**
- Create: `src/candide/plugins/symbol_graph.py` (registers commands, owns the `SymbolGraph`)
- Modify: plugin registration (where other plugins are loaded; grep `python_lang` in `app.py` /
  `core/plugins.py`), the file watcher / save hook to call `SymbolGraph.forget`
- Test: `tests/plugins/test_symbol_graph.py`, one case in `tests/test_mcp_server.py`

**Interfaces:**
- Consumes: Tasks 5 and 6.
- Produces commands (non-mutating; arguments as named):
  `graph.callers(path: str, line: int, character: int, limit: int = 50) -> dict`, and the same for
  `graph.callees`, `graph.supertypes`, `graph.subtypes`, `graph.members`;
  `graph.changed_symbols(ref: str = "", limit: int = 50) -> dict` (items have `deleted`, and
  `callers` per changed symbol, each limited).
  Lines and characters are 0-based (LSP), said in each command's docstring (the MCP tool text).
  A position that is not on a symbol resolves through `definition` first; nothing there gives
  `{"status": "unavailable", "reason": "no symbol at path:line:character"}`. A language whose
  server is not running starts it and waits up to 20 s. clangd's indexing progress (`$/progress`
  while background indexing) sets `partial: true`; if Candide does not track progress yet, track
  the clangd `"backgroundIndexProgress"` work-done token in the session.
- [ ] **Step 1: Write failing tests** with a fake provider: each command returns the shape in
  Global Constraints; limit and `total`; no symbol at the position (Review Focus 2); a refused
  relation is `unavailable` (Review Focus 4); `changed_symbols` on a temp repo; a saved file drops
  its cached answers; the MCP test lists `graph.callers` as a tool and calls it.
- [ ] **Step 2: Run** `-k "symbol_graph or mcp"`; expect failures.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests, then the Candide full suite.**
- [ ] **Step 5: Commit** `feat(graph): symbol graph commands, callable over MCP`.

### Task 8 (Candide): the Symbol graph panel

**Files:**
- Create: `src/candide/ui/symbol_graph_panel.py`
- Modify: `src/candide/plugins/symbol_graph.py` (panel commands), the editor context menu (grep
  `context_menu` in `src/candide/ui/`), the default dock layout
- Test: `tests/ui/test_symbol_graph_panel.py`

**Interfaces:**
- Consumes: Task 3 `prism.Diagram`, `vb.diagram`; Task 5 `SymbolGraph.related_async`; Task 6/7
  changed symbols.
- Produces commands: `graph.show_symbol()` (the caret of the current editor), `graph.show(path,
  line, character)`, `graph.show_changes(ref: str = "")`, `graph.back()`, `graph.forward()`; editor
  context menu "Show in symbol graph".
- Panel: a dock panel "Symbol graph": the diagram above, a read-only highlighted code view of the
  selected card below (the code editor in read-only mode, scrolled to the card's line). The centre
  card (family by kind: "function", "method", "class", "external" for `in_project=False`), up to 12
  callers linked into it, up to 12 callees out of it, supertypes linked into it and subtypes out of
  it, then `tidy(pinned={centre: 0})`. More than 12: a "+K more" card; clicking it fills a filterable
  list (PRISM list with filter) in place of the code view; a row there recentres. A relation that is
  `unavailable` shows a muted card "callees: not available" with the reason as its subtitle. A
  `recursive` centre gets subtitle "recursive". Click a card: code view shows it. Activate (double
  click / Enter): it becomes the centre (history pushed); external cards open in the editor instead.
  Answers arrive asynchronously: the centre appears at once, relations as they come; a stale answer
  (the centre changed meanwhile) is ignored. `show_changes`: the changed symbols as pinned column 0,
  their callers left; deleted ones listed in the status line, not drawn.
- [ ] **Step 1: Write failing tests** (headless, fake provider): show on a function draws centre +
  callers + callees with links (inspect the diagram's cards and links); 20 callers give 12 cards and
  "+8 more"; activating a caller recentres and `back()` returns; an unavailable relation gives the
  "not available" card; a late answer for an old centre is ignored; `show_changes` pins the changed
  symbols; the caret on whitespace leaves the graph as it was and says why in the status line.
- [ ] **Step 2: Run** `-k symbol_graph_panel`; expect failures.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Look at it:** run Candide on its own source in the container with the offscreen
  driver if a screenshot path exists (grep `screenshot` in tests/ui), or say it was not looked at.
- [ ] **Step 5: Run the tests, then the Candide full suite.**
- [ ] **Step 6: Commit** `feat(ui): Symbol graph panel`.
