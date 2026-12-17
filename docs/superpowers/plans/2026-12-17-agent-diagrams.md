# Agent diagrams (Candide part) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An agent (or a `.mmd` file, or a mermaid block in Markdown) shows a Mermaid flowchart or class diagram in the Symbol graph panel, drawn by PRISM, with its boxes anchored to code and its boxes and arrows checked against the code by the language servers.

**Architecture:** A pure parser (`core/mermaid.py`) turns the text into boxes, arrows and groups. A checker (`core/diagram_check.py`) resolves each box's anchor and checks each arrow through a small blocking facade over the code model, so it is tested with fakes. A plugin (`plugins/diagrams.py`) owns the current diagram, runs the checks on its own worker threads, caches answers, and answers the `diagram.*` commands (so they are MCP tools). The Symbol graph panel gets a "diagram" view kind next to the symbol graph and the module map, drawn with PRISM's `connect`/`add_group`/`lines`/emphasis API (prism-gui 0.1.11).

**Tech Stack:** Python 3, prism-gui >= 0.1.11 (`prism.Diagram`), LSP through `candide.core.code_model.CodeModel`, pytest.

**Spec:** `docs/superpowers/specs/2026-12-16-agent-diagrams-design.md` (sections "The subset", "Checking", "The look", "Commands"). Part 1 (PRISM) is done and released.

## Global Constraints

- No new dependency: the parser is ours. Anything outside the subset is an error naming its line; `%%` comments are ignored; `style`, `classDef`, `class X:::y`-style styling lines and `linkStyle` are ignored without an error.
- Every arrow is its own: `A --> B`, `A -.-> B` and `B --> A` are three arrows. An arrow's identity is `(source id, target id, n)`, n = its 0-based order among arrows with the same pair in the text.
- A box with no `click` whose label is not a bare identifier (`[A-Za-z_][A-Za-z0-9_]*`) is unanchored: neutral look, its arrows not checked.
- Broken and unconfirmed must never look like checked: broken box and unconfirmed arrow use emphasis `"flagged"`; unknown uses `"muted"`.
- Never block the UI: the diagram shows at once; checks fill in. Partial answers (a server still indexing) are reported as `partial` and never cached.
- Plain data in `core/`; threads and UI in plugins and panels; observers fire on worker threads, the panel posts to the UI thread.
- Every LSP-dependent behaviour is tested once against the real servers (basedpyright, clangd).
- Tests on Coder only (`~/candide/.cvenv`, `PYTHONPATH=~/PRSIM/builddir/python`, run from outside the repo root), one pytest run at a time, in the foreground.
- Commits on `main`, explicit pathspecs, ending `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never push.
- A deliberate cut gets a `simplify:` comment naming the ceiling and the upgrade path.

## Review Focus

1. A diagram with a parse error on line 7 of a Markdown file: the reported line is the Markdown file's line, not the block's (Task 1 test, Task 3 test).
2. The agent calls `diagram.show` again while the previous diagram's checks are still running: old results never land on the new diagram (Task 3 test).
3. A box anchored in a file no language server handles (`README.md#Intro`, `meson.build`): unknown, not broken (Task 2 test).
4. Two arrows between the same pair with different kinds (`A --> B` and `A -.-> B`): each drawn, each clickable, each with its own check (Task 4 test).
5. An edit to a file while a diagram is shown clears the cache, and a `.mmd` file saved on disk re-shows (Task 3 tests).

## Interpretations (Claude's calls, recorded here so the implementer does not re-decide)

- `RL` draws as `left_to_right`, `BT` as `top_to_bottom` (PRISM has no reversed directions). `classDiagram` without a `direction` line is `top_to_bottom`; `direction LR|RL|TB|TD|BT` inside it is accepted.
- `Base <|-- Derived`: source Derived, target Base, kind `extends`; drawn `connect(Derived, Base, head="triangle")`. `A *-- B`: source A, target B, kind `owns`, drawn `connect(B, A, head="diamond")` (the diamond sits at the owner); `o--` the same with `open_diamond`, kind `has`.
- A diagram with any parse error is not shown; the report lists the errors and the panel keeps its current view.
- An arrow with a broken, ambiguous-unresolved or unanchored end is `unchecked`, not unconfirmed (the box already says what is wrong).
- Lines in reports are 1-based, counted in the file the text came from.
- The selection the agent reads is the last box or arrow the user clicked, kept by Mermaid id across re-shows; a click on the background does not clear it. `simplify:` PRISM has no background-click callback; upgrade when it gains one.
- Each check result change redraws the whole diagram (coalesced, as the symbol graph does); only the first draw fits the view.

---

### Task 1: The Mermaid subset parser

**Files:**
- Create: `src/candide/core/mermaid.py`
- Test: `tests/core/test_mermaid.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class Box:
      id: str; label: str; line: int          # line of first mention
      anchor: str | None = None               # the click target, verbatim: "path#symbol", "path", "#symbol"
      members: tuple[str, ...] = ()           # class diagram member lines, in order
      group: str | None = None                # innermost subgraph id
      is_class: bool = False                  # declared in a classDiagram
  @dataclass(frozen=True)
  class Arrow:
      source: str; target: str; kind: str     # "uses" | "indirect" | "extends" | "owns" | "has"
      style: str; head: str                   # PRISM names: "solid"|"dashed"|"thick"; "arrow"|"triangle"|"diamond"|"open_diamond"
      label: str; line: int; n: int           # n: order among arrows with the same (source, target)
  @dataclass(frozen=True)
  class Group:
      id: str; title: str; parent: str | None; line: int
  @dataclass(frozen=True)
  class ParseError:
      line: int; message: str
  @dataclass(frozen=True)
  class Parsed:
      kind: str                               # "flowchart" | "class"
      direction: str                          # "left_to_right" | "top_to_bottom"
      boxes: tuple[Box, ...]; arrows: tuple[Arrow, ...]; groups: tuple[Group, ...]
      errors: tuple[ParseError, ...]
  @dataclass(frozen=True)
  class Block:
      first_line: int; text: str              # first_line: 1-based line of the block's first text line in the Markdown file
  def parse(text: str, first_line: int = 1) -> Parsed
  def mermaid_blocks(markdown: str) -> list[Block]
  def is_identifier(label: str) -> bool
  ```

- [ ] **Step 1: Write the failing tests** in `tests/core/test_mermaid.py`:
  - `test_flowchart_shapes_and_direction`: `parse("flowchart LR\n  A[Parse input] --> B(Check)\n  C{Ask} --> D((End))\n")` → `kind == "flowchart"`, `direction == "left_to_right"`, box ids `["A","B","C","D"]` in first-mention order, `A.label == "Parse input"`, a box mentioned without a shape has its id as label.
  - `test_graph_td_is_top_to_bottom`: `parse("graph TD\nA-->B\n").direction == "top_to_bottom"`; `BT` too; `RL` is `left_to_right`.
  - `test_arrow_forms`: in one flowchart, `A --> B`, `A -- calls --> B`, `A -->|reads| B`, `A -.-> B`, `A ==> B` give five arrows A→B with `(kind, style, head, label, n)` = `("uses","solid","arrow","",0)`, `("uses","solid","arrow","calls",1)`, `("uses","solid","arrow","reads",2)`, `("indirect","dashed","arrow","",3)`, `("uses","thick","arrow","",4)`.
  - `test_reverse_pair_is_its_own_arrow`: `A --> B` then `B --> A` → two arrows, both `n == 0`.
  - `test_subgraphs_nest`: `subgraph core [Core]` containing `subgraph text` containing `A`, then `end`, `end`, then `B` → groups `core` (title "Core", parent None) and `text` (title "text", parent "core"); `A.group == "text"`, `B.group is None`.
  - `test_click_sets_the_anchor`: `click A "src/a.py#Field.observe"` → `A.anchor == "src/a.py#Field.observe"`; also `click A href "x.py"` form is accepted.
  - `test_class_diagram`: `classDiagram\n  class Field {\n    +value() T\n    -subscribers_\n  }\n  Base <|-- Derived\n  A *-- B\n  A o-- C\n  A --> D\n  A ..> E\n  Field : +set(v)\n` → kind "class", direction "top_to_bottom", `Field.members == ("+value() T", "-subscribers_", "+set(v)")`, `Field.is_class`; arrows: `(Derived, Base, "extends", "solid", "triangle")`, `(A, B, "owns", "solid", "diamond")`, `(A, C, "has", "solid", "open_diamond")`, `(A, D, "uses", "solid", "arrow")`, `(A, E, "uses", "dashed", "arrow")`.
  - `test_class_diagram_direction_line`: `classDiagram\ndirection LR\n` → `left_to_right`.
  - `test_comments_and_styling_are_ignored`: `%% note`, `style A fill:#f9f`, `classDef x fill:#f00`, `linkStyle 0 stroke:red` → no errors, no boxes from them.
  - `test_unknown_line_is_an_error_with_its_line`: `parse("flowchart LR\nA --> B\nsequenceDiagram stuff\n", first_line=10).errors == (ParseError(12, ...),)` and the message quotes the line.
  - `test_unclosed_subgraph_and_stray_end`: an unclosed `subgraph` reports the subgraph's line; a stray `end` reports its line.
  - `test_unknown_header`: `parse("sequenceDiagram\n")` → one error at line 1 naming the accepted headers.
  - `test_mermaid_blocks`: a Markdown text with a ```` ```python ```` block and two ```` ```mermaid ```` blocks (the second at file line 9) → two `Block`s, the second with `first_line == 10` and its text without the fences.
  - `test_is_identifier`: `"Field"` yes, `"Parse input"` no, `"a.b"` no.

- [ ] **Step 2: Run them to verify they fail**
  Run: `cd /tmp && PYTHONPATH=~/PRSIM/builddir/python ~/candide/.cvenv/bin/python -m pytest ~/candide/tests/core/test_mermaid.py -q -p no:cacheprovider`
  Expected: collection error, `No module named 'candide.core.mermaid'`.

- [ ] **Step 3: Implement `parse` and `mermaid_blocks`** — a line-by-line parser with one regex per statement form (header, `direction`, `subgraph`/`end`, `click`, `class X {` … `}`, `X : member`, node-with-shape, arrow chain with optional label). Ignored-line prefixes: `%%`, `style `, `classDef `, `class ` followed by `:::`, `linkStyle `. Arrow statements may use shaped nodes on either side (`A[x] --> B(y)`).

- [ ] **Step 4: Run them to verify they pass** (same command). Expected: all pass.

- [ ] **Step 5: Commit**
  ```bash
  git add src/candide/core/mermaid.py tests/core/test_mermaid.py
  git commit -m "feat(diagrams): a parser for the Mermaid flowchart and class diagram subset"
  ```

---

### Task 2: Resolving anchors and checking arrows

**Files:**
- Create: `src/candide/core/diagram_check.py`
- Test: `tests/core/test_diagram_check.py`

**Interfaces:**
- Consumes: `Box`, `Arrow`, `is_identifier` (Task 1); `Symbol`, `HierarchyItem`, `Unavailable` (`candide.core.code_model`); `Location`, `Range`, `Position` (`candide.core.location`).
- Produces:
  ```python
  class Lsp(Protocol):                         # blocking; each may raise Unavailable or TimeoutError
      def has_server(self, path: str) -> bool
      def indexing(self, path: str) -> bool
      def exists(self, path: str) -> bool
      def symbols(self, path: str) -> list[Symbol]
      def workspace_symbols(self, name: str) -> list[Symbol]
      def references(self, at: Location) -> list[Location]
      def supertypes(self, at: Location) -> list[HierarchyItem]
      def definition(self, at: Location) -> list[Location]
      def imports(self, path: str) -> set[str]          # workspace paths `path` imports/includes
  @dataclass(frozen=True)
  class Resolution:
      status: str            # "ok" | "broken" | "ambiguous" | "unanchored" | "unknown"
      location: Location | None = None        # the symbol's name, or line 0 of a file anchor
      ranges: tuple[Location, ...] = ()       # where a use counts: extent(s), or the whole file
      kind: str = ""                          # the symbol kind, "file" for a file anchor
      others: tuple[Location, ...] = ()       # the other candidates when ambiguous
      reason: str = ""                        # why unknown/broken
      partial: bool = False
  @dataclass(frozen=True)
  class ArrowCheck:
      status: str            # "confirmed" | "unconfirmed" | "unknown" | "unchecked"
      reason: str = ""
      partial: bool = False
  def resolve(box: Box, lsp: Lsp) -> Resolution
  def check(arrow: Arrow, source: Resolution, target: Resolution, lsp: Lsp) -> ArrowCheck
  WHOLE_FILE: Range                          # Range(Position(0, 0), Position(10**9, 0))
  ```

- [ ] **Step 1: Write the failing tests** with a `FakeLsp` (dict-driven; a value that is an exception is raised) in `tests/core/test_diagram_check.py`:
  - `test_path_and_symbol_resolves_to_the_symbol`: anchor `"a.py#Field"`, symbols of a.py contain class `Field` with extent lines 0–9 → `status "ok"`, `location` = Field's name, `ranges == (Location("a.py", extent),)`, `kind == "class"`.
  - `test_dotted_and_qualified_names_match_the_container`: `"a.py#Field.observe"` and `"a.hpp#prism::core::Field"` pick the symbol whose name is the last part and whose `container` is the part before it (when there is one).
  - `test_no_match_is_broken`: `"a.py#Nope"` → `"broken"`, reason names `Nope` and `a.py`.
  - `test_missing_file_is_broken`: `exists` false → `"broken"`.
  - `test_several_matches_are_ambiguous_and_use_the_first`: two `run` symbols → `"ambiguous"`, `location` = the first, `others` = the second.
  - `test_path_alone_anchors_the_whole_file`: `"meson.build"` (no server) → `"ok"`, `kind "file"`, `ranges == (Location("meson.build", WHOLE_FILE),)`.
  - `test_hash_alone_uses_workspace_symbols`: `"#Field"` → workspace_symbols("Field") filtered by exact name.
  - `test_class_without_click_is_looked_up_by_name`: `Box("Field","Field",1,is_class=True)` → workspace lookup; `Box("P","Parse input",1)` → `"unanchored"`; `Box("Parser","Parser",1)` (bare identifier) → workspace lookup.
  - `test_no_language_server_is_unknown`: `"README.md#Intro"` with `has_server` false → `"unknown"`, reason says no language server.
  - `test_server_error_and_indexing`: `symbols` raising `Unavailable("down")` → `"unknown"` with reason "down"; `indexing` true and no match → `"unknown"` with `partial=True` (a server still reading the project answers "none").
  - `test_cpp_definition_ranges_count_too`: a header symbol whose `definition` points into `a.cpp` gets both extents in `ranges`.
  - `test_uses_confirmed_by_a_reference_inside_the_source_range`: references of the target include a location inside one of the source's ranges → `"confirmed"`; outside → `"unconfirmed"`.
  - `test_owns_and_has_check_references_like_uses`.
  - `test_extends_uses_supertypes`: `Arrow(source="Derived", target="Base", kind="extends")`, supertypes(Derived) contains an item at Base's location → confirmed; contains only another class → unconfirmed; an item with Base's name but another location (a header/definition pair) → confirmed.
  - `test_indirect_is_unchecked`: `kind "indirect"` → `"unchecked"`.
  - `test_an_unresolved_end_is_unchecked`: either end `"broken"`, `"unanchored"` or `"unknown"` → `"unchecked"`.
  - `test_file_target_uses_imports`: target `kind "file"` → confirmed when `imports(source path)` contains the target path, else unconfirmed.
  - `test_reference_failure_is_unknown`: `references` raising `TimeoutError` → `"unknown"`, reason mentions the timeout.

- [ ] **Step 2: Run them to verify they fail**
  Run: `cd /tmp && PYTHONPATH=~/PRSIM/builddir/python ~/candide/.cvenv/bin/python -m pytest ~/candide/tests/core/test_diagram_check.py -q -p no:cacheprovider`
  Expected: `No module named 'candide.core.diagram_check'`.

- [ ] **Step 3: Implement `resolve` and `check`**. Matching a name: split the symbol part on `::` or `.`; the last part must equal `Symbol.name`; when there are more parts, the one before it must equal `Symbol.container`. A symbol's range is its `extent` (fall back to its name's location when `extent` is None). "Inside" means same path and the reference's start lies within the range.

- [ ] **Step 4: Run them to verify they pass** (same command).

- [ ] **Step 5: Commit**
  ```bash
  git add src/candide/core/diagram_check.py tests/core/test_diagram_check.py
  git commit -m "feat(diagrams): resolve a box's anchor and check an arrow against the code"
  ```

---

### Task 3: The diagrams plugin and its commands

**Files:**
- Create: `src/candide/plugins/diagrams.py`
- Modify: `src/candide/plugins/symbol_graph.py` (add a public `opened(path: str, seconds: float) -> contextlib.AbstractContextManager[None]` wrapping `_use`, so another plugin can keep a document open while it asks its server)
- Modify: `pyproject.toml` (entry point `diagrams = "candide.plugins.diagrams:activate"` after `module_map`)
- Modify: `src/candide/core/core.py` (`self.diagrams: "DiagramsPlugin | None" = None`, as `symbol_graph`)
- Test: `tests/plugins/test_diagrams_plugin.py`

**Interfaces:**
- Consumes: `parse`, `mermaid_blocks`, `Parsed` (Task 1); `resolve`, `check`, `Lsp`, `Resolution`, `ArrowCheck` (Task 2); `core.symbol_graph` (looked up at use time: plugin order is not guaranteed) and `core.module_map.uses()` for `Lsp.imports`.
- Produces:
  ```python
  ArrowKey = tuple[str, str, int]                     # (source, target, n)
  @dataclass(frozen=True)
  class Shown:
      parsed: Parsed; source: str
      path: str | None; index: int; first_line: int   # where it came from (show_file), else None/0/1
      generation: int
  class DiagramsPlugin:
      def show(self, source: str) -> dict             # command diagram.show
      def show_file(self, path: str, index: int = 0) -> dict   # command diagram.show_file
      def check(self, wait_seconds: float = 0) -> dict         # command diagram.check
      def selection(self) -> dict                     # command diagram.selection
      def select(self, kind: str, key: str | ArrowKey | None) -> None   # the panel: "box" + id, "arrow" + ArrowKey, or "none"
      def current(self) -> Shown | None
      def boxes(self) -> dict[str, Resolution]        # results so far, by box id
      def arrows(self) -> dict[ArrowKey, ArrowCheck]
      def observe(self, callback: Callable[[], None]) -> Callable[[], None]  # fires on a worker thread: new diagram or new results
      def stop(self) -> None
  def activate(core) -> Callable[[], None]            # sets core.diagrams
  ```
  Report shapes (exact keys):
  - `show`/`show_file`: `{"status": "ok", "errors": [{"line", "message"}], "boxes": n, "arrows": n}`; `"status": "error"` with `errors` when parsing failed (nothing shown); `show_file` on a missing file or block index: `{"status": "error", "errors": [{"line": 0, "message": ...}], "boxes": 0, "arrows": 0}`.
  - `check`: `{"status": "ok"|"none", "broken": [{"id","line","anchor","reason"}], "ambiguous": [{"id","line","anchor","others": ["path:line"]}], "unconfirmed": [{"from","to","n","line","kind"}], "unknown": [{"id"} or {"from","to","n"}, + "line","reason"], "partial": bool}`; `partial` is true while checks are still running or any answer was partial.
  - `selection`: `{"kind": "none"}`, or for a box `{"kind": "box", "id", "label", "anchor", "path", "line" (1-based code line or None), "mermaid_line", "check"}`, or for an arrow `{"kind": "arrow", "from", "to", "n", "label", "mermaid_line", "check"}`; `check` is the status string.

- [ ] **Step 1: Write the failing tests** in `tests/plugins/test_diagrams_plugin.py`, with a fake `Lsp` injected (`DiagramsPlugin(core, lsp=fake)`; the default builds the real facade):
  - `test_show_reports_counts_and_runs_the_checks`: show a 2-box, 1-arrow flowchart; report `{"status": "ok", "errors": [], "boxes": 2, "arrows": 1}`; `check(wait_seconds=5)` has `partial False` and the expected `broken`/`unconfirmed` entries.
  - `test_a_parse_error_shows_nothing`: after a good diagram, `show("flowchart LR\nA ~~> B\n")` → status "error", line 2; `current()` is still the good one.
  - `test_check_without_a_diagram`: `check()` → `{"status": "none", ...}` with empty lists.
  - `test_check_waits_then_reports_partial`: a fake whose `references` blocks on an event: `check(wait_seconds=0.1)["partial"] is True`; after releasing, `check(wait_seconds=5)["partial"] is False`.
  - `test_a_new_diagram_drops_the_old_results`: the first diagram's check blocks; show a second; release; the second's `boxes()` never contains the first's ids.
  - `test_answers_are_cached_until_an_edit`: showing the same diagram twice calls `symbols` once; a `documents` "change" event (or a workspace change) for any path clears the cache, and the next show asks again. Partial answers are not cached.
  - `test_show_file_mmd_and_markdown_block`: `docs/d.mmd` shows; `docs/d.md` with two mermaid blocks, `index=1`, an error on the block's 2nd line → error line = file line of that block line; `index=5` → error "no mermaid block 5".
  - `test_show_file_uses_the_open_document_text`: an open, unsaved document's text wins over the disk.
  - `test_a_shown_file_reshows_when_it_changes_on_disk`: after `show_file("d.mmd")`, rewrite the file and fire the workspace observer with `{"d.mmd"}` → `current().parsed` has the new boxes.
  - `test_selection_box_and_arrow`: `select("box", "A")` → `selection()` with `kind "box"`, `id "A"`, `anchor`, `path`, `line` (1-based), `check "ok"`; `select("arrow", ("A","B",0))` → arrow fields; `select("none", None)` → `{"kind": "none"}`.
  - `test_selection_survives_a_reshow_by_id`: select box `A`, show a new diagram that still has `A` → still selected; one without `A` → `{"kind": "none"}`.
  - `test_commands_are_registered`: `core.commands` lists `diagram.show`, `diagram.show_file`, `diagram.check`, `diagram.selection`.
  - `test_observers_fire_on_show_and_on_results`.

- [ ] **Step 2: Run them to verify they fail**
  Run: `cd /tmp && PYTHONPATH=~/PRSIM/builddir/python ~/candide/.cvenv/bin/python -m pytest ~/candide/tests/plugins/test_diagrams_plugin.py -q -p no:cacheprovider`
  Expected: `No module named 'candide.plugins.diagrams'`.

- [ ] **Step 3: Implement the plugin.** Checks run on a 2-worker `ThreadPoolExecutor` named `candide-diagrams`: resolve every box, then check every arrow whose ends are resolved; each result is stored under the generation it was started for and dropped if `current().generation` moved on; observers fire after each stored result. The cache maps `(anchor or "name:"+label, is_class)` → `Resolution` and `(source resolution location, target resolution location, kind)` → `ArrowCheck`; it is cleared on any `documents` "change" event and any workspace change (`simplify:` as `SymbolGraph.forget`: any edit may change any answer; upgrade with per-file dependencies). The real `Lsp` facade opens a document through `core.symbol_graph.opened(path, WAIT_SECONDS)` before asking its server, uses `core.languages.for_path` + `code_model.provider_of` for `has_server`/`indexing`, waits `WAIT_SECONDS` (import it from `candide.plugins.symbol_graph`), and reads `imports` from `core.module_map.uses()` (empty set when the module map is absent). `check(wait_seconds)` waits on a `threading.Condition` signalled when the pending count reaches zero.

- [ ] **Step 4: Run them to verify they pass** (same command), then the whole suite once:
  Run: `cd /tmp && PYTHONPATH=~/PRSIM/builddir/python ~/candide/.cvenv/bin/python -m pytest ~/candide/tests -q -p no:cacheprovider -x`
  Expected: all pass (the earlier baseline was 1758 passed, 6 skipped, plus this plan's new tests).

- [ ] **Step 5: Commit**
  ```bash
  git add src/candide/plugins/diagrams.py src/candide/plugins/symbol_graph.py src/candide/core/core.py pyproject.toml tests/plugins/test_diagrams_plugin.py
  git commit -m "feat(diagrams): diagram.show, show_file, check and selection, with checks on worker threads"
  ```

---

### Task 4: The diagram view in the Symbol graph panel

**Files:**
- Modify: `src/candide/ui/symbol_graph_panel.py`
- Test: `tests/ui/test_symbol_graph_panel.py` (new tests appended; reuse its fakes)

**Interfaces:**
- Consumes: `DiagramsPlugin.current/boxes/arrows/observe/select` (Task 3); `prism.Diagram.add(title, subtitle, family, tooltip, lines, group, emphasis)`, `connect(from_, to, label, style, head, emphasis) -> int`, `add_group(title, parent) -> int`, `set_direction(direction)`, `on_link_click(callback)`.
- Produces:
  ```python
  @dataclass(frozen=True)
  class DiagramCard:            # one per box
      box_id: str; title: str; subtitle: str; family: str; tooltip: str
      lines: tuple[str, ...]; group: str | None; emphasis: str
      location: Location | None  # where a double click goes
  @dataclass(frozen=True)
  class DiagramLink:            # one per arrow, in draw order (from_/to already flipped for diamonds/triangle)
      key: tuple[str, str, int]; from_: str; to: str
      label: str; style: str; head: str; emphasis: str
  @dataclass(frozen=True)
  class DiagramPlan:
      direction: str; groups: tuple[Group, ...]
      cards: tuple[DiagramCard, ...]; links: tuple[DiagramLink, ...]
  def diagram_plan(shown: Shown, boxes: dict[str, Resolution], arrows: dict[ArrowKey, ArrowCheck]) -> DiagramPlan
  SymbolGraphPanel.show_diagram() -> None      # draws core.diagrams.current(), pushes ("diagram", Shown) on the history
  ```

- [ ] **Step 1: Write the failing tests**:
  - `test_diagram_plan_cards`: a resolved box → `subtitle "a.py:3"` (1-based), `family` from `FAMILY_OF_KIND` (`"class"` for a class), `emphasis "normal"`; broken → `"flagged"`, subtitle = the anchor; unknown → `"muted"`; unanchored → family `"external"`, `"normal"`; a pending box (no result yet) → `"normal"`, subtitle `""`; class members become `lines`.
  - `test_diagram_plan_links`: uses/indirect/thick/extends/owns/has map to the style and head names of Task 1, with `from_`/`to` flipped for `extends` (`Derived→Base`, triangle at Base) and owns/has (`B→A`, diamond at A); unconfirmed → `"flagged"` and label suffixed `" ?"`; unknown → `"muted"`.
  - `test_show_diagram_draws_groups_cards_and_links`: with a fake plugin holding a parsed flowchart (nested subgraphs, 3 boxes, 2 arrows between the same pair), a draw-recording fake diagram (as the existing panel tests use for `link`) records 2 `add_group` calls (the inner one with the outer's id as parent), 3 `add` calls, 2 `connect` calls between the same pair, and `set_direction("left_to_right")` before `tidy`.
  - `test_clicks_select_by_mermaid_id`: `panel.clicked(card_id)` → plugin `select("box", "A")`; the link-click callback with a link id → `select("arrow", ("A","B",1))`.
  - `test_double_click_opens_the_code`: `activated(card_id)` on a resolved box → `open_at(location)`; on a file anchor → line 0; on an unanchored box → nothing.
  - `test_results_redraw_without_refitting`: plugin observer fires twice → one coalesced redraw, `fit` called only by the first draw.
  - `test_back_returns_to_the_symbol_graph_and_forward_reshows_the_diagram`: history `centre` → `diagram`; `back()` redraws the symbol graph; `forward()` calls `core.diagrams.show(source)` again (re-parse) for a text diagram, `show_file(path, index)` for a file one.

- [ ] **Step 2: Run them to verify they fail**
  Run: `cd /tmp && PYTHONPATH=~/PRSIM/builddir/python ~/candide/.cvenv/bin/python -m pytest ~/candide/tests/ui/test_symbol_graph_panel.py -q -p no:cacheprovider`
  Expected: the new tests fail with `ImportError: cannot import name 'diagram_plan'`.

- [ ] **Step 3: Implement** `diagram_plan` (pure) and the view: the panel subscribes to `core.diagrams.observe` (if present) and posts to the UI thread; a new diagram (generation changed) pushes a history entry and draws with `fit=True`; results for the same generation redraw coalesced with `fit=False`. Drawing: `clear()`, `set_direction`, groups parent-first (`add_group`), cards (`add`), links (`connect`), `tidy()`, then `fit()` when asked. Keep maps card id → box id and link id → `ArrowKey`; `on_link_click` registered once in `__init__`. The symbol and module views keep using `_draw` and `link()` (their meaning must not change); before drawing them set the direction back to `"left_to_right"`.

- [ ] **Step 4: Run them to verify they pass** (same command).

- [ ] **Step 5: Commit**
  ```bash
  git add src/candide/ui/symbol_graph_panel.py tests/ui/test_symbol_graph_panel.py
  git commit -m "feat(diagrams): the Symbol graph panel draws a checked diagram, clickable boxes and arrows"
  ```

---

### Task 5: Opening `.mmd` files and "Show diagram" in Markdown

**Files:**
- Modify: `src/candide/app.py` (`_open`, `_go_chosen`, the editor context menu items)
- Modify: `src/candide/ui/context_menus.py` (`editor_items(markdown: bool = False)` adds `"Show diagram"` after `"Module map"` when true)
- Test: `tests/ui/test_context_menus.py`, `tests/test_app.py` (append)

**Interfaces:**
- Consumes: `DiagramsPlugin.show_file` (Task 3), `SymbolGraphPanel.show_diagram` (Task 4), `mermaid_blocks` (Task 1).
- Produces: nothing new for later tasks.

- [ ] **Step 1: Write the failing tests**:
  - `test_editor_items_offer_show_diagram_in_markdown`: `"Show diagram" in editor_items(markdown=True)`, not in `editor_items()`.
  - `test_opening_an_mmd_file_shows_its_diagram` (app test, existing harness): open `d.mmd` → `core.diagrams.current().path == "d.mmd"` and the panel's history ends with a diagram entry.
  - `test_show_diagram_uses_the_block_under_the_caret`: a Markdown file with two mermaid blocks, caret in the second → `show_file(path, 1)`; caret outside any block → status "Put the caret in a mermaid block", nothing shown.

- [ ] **Step 2: Run them to verify they fail**
  Run: `cd /tmp && PYTHONPATH=~/PRSIM/builddir/python ~/candide/.cvenv/bin/python -m pytest ~/candide/tests/ui/test_context_menus.py ~/candide/tests/test_app.py -q -p no:cacheprovider`
  Expected: the three new tests fail.

- [ ] **Step 3: Implement**: in `_open`, after the document is shown, a path ending in `.mmd` calls `core.diagrams.show_file(key)` on a worker (the plugin's `show_file` does not block on the server, but keep the UI thread free of file reads) and reveals the Symbol graph panel; the context menu uses `editor_items(markdown=_is_markdown(path))`; "Show diagram" finds the block whose line span holds the caret line via `mermaid_blocks(document.text)`.

- [ ] **Step 4: Run them to verify they pass** (same command).

- [ ] **Step 5: Commit**
  ```bash
  git add src/candide/app.py src/candide/ui/context_menus.py tests/ui/test_context_menus.py tests/test_app.py
  git commit -m "feat(diagrams): opening a .mmd file or Show diagram on a Markdown block draws it"
  ```

---

### Task 6: End to end against the real language servers

**Files:**
- Create: `tests/plugins/test_diagrams_real.py`

**Interfaces:**
- Consumes: everything above through `core.commands.run("diagram.show" | "diagram.check", ...)`; the fixture pattern of `tests/plugins/test_symbol_graph_real.py` (`_core`, `needs_basedpyright`, `needs_clangd`), activating `python_lang`, `cpp_lang`, `symbol_graph`, `module_map`, `diagrams`.

- [ ] **Step 1: Write the tests** (they exercise code already written; each must pass, and each must be shown to fail by breaking one thing on purpose — say which in the report):
  - `test_python_class_diagram_checks` (basedpyright, timeout 120): the `PY` source of the symbol graph real test, `classDiagram\n  Base <|-- Child\n  Child --> helper\n  Child --> Nope\n  click Base "a.py#Base"\n  click Child "a.py#Child"\n  click helper "a.py#helper"\n  click Nope "a.py#Nope"\n` → loop on `diagram.check(wait_seconds=5)` until `partial` is false (60 s deadline): `broken == [Nope]`, `Base <|-- Child` confirmed (not in `unconfirmed`), `Child --> helper` unconfirmed (Child does not call helper directly: Base.run does).
  - `test_cpp_flowchart_checks` (clangd, timeout 120): the `CPP` source, in `a.hpp` + `a.cpp` (helper defined in the `.cpp`, declared in the header): `flowchart LR\n  B[Base] --> H[helper]\n  C[Child] --> H\n  click B "a.hpp#Base"\n  click C "a.hpp#Child"\n  click H "a.hpp#helper"\n` with a `compile_commands.json` naming `a.cpp` → `B --> H` confirmed, `C --> H` unconfirmed.

- [ ] **Step 2: Run them**
  Run: `cd /tmp && PYTHONPATH=~/PRSIM/builddir/python ~/candide/.cvenv/bin/python -m pytest ~/candide/tests/plugins/test_diagrams_real.py -q -p no:cacheprovider`
  Expected: 2 passed (not skipped: basedpyright and clangd are on Coder). A failure here is a real bug in Tasks 2–3: fix it there with its own failing unit test first.

- [ ] **Step 3: Run the whole suite**
  Run: `cd /tmp && PYTHONPATH=~/PRSIM/builddir/python ~/candide/.cvenv/bin/python -m pytest ~/candide/tests -q -p no:cacheprovider`
  Expected: all pass.

- [ ] **Step 4: Commit**
  ```bash
  git add tests/plugins/test_diagrams_real.py
  git commit -m "test(diagrams): checks against basedpyright and clangd"
  ```

- [ ] **Step 5: Look at it.** Coder has no display, so the controller asks the user to open a `.mmd` file in Candide and judge the look; findings become follow-ups.
