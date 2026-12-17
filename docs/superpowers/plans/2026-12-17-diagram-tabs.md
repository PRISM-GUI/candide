# Diagram tabs Implementation Plan

> **For agentic workers:** steps use `- [ ]`. TDD: every behaviour change starts with a failing test.

**Goal:** every diagram shows in its own editor tab, with its own board, checks and status line;
the Symbol graph panel no longer shows diagrams.

**Spec:** `docs/superpowers/specs/2026-12-17-start-window-and-diagram-tabs-design.md`, part 2.

**Tech:** Python, PRISM (`prism.Diagram`, the dock's document tabs), pytest.

## Global constraints

- Tab keys: `diagram:<path>` (a `.mmd` file, block 0), `diagram:<path>#<n>` (the n-th mermaid
  block of a Markdown file, 1-based in the key, `index = n - 1`; block 0 of a Markdown file is
  `#1`), `diagram:agent:<name>` (an agent's, `name` defaulting to `diagram`).
- Tab titles: `◇ <file name>`, `◇ <file name> #<n>`, `◇ <name>` (agent's; default `◇ agent diagram`).
- Ruling (made by the controller): `diagram.show(source, name="")` — the same name replaces that
  tab (an agent iterating on one diagram), another name opens another tab.
- `diagram.check` and `diagram.selection` answer for the focused diagram: the diagram tab made
  current last, or the one shown last. Their report shapes do not change.
- One checker engine: the LSP facade, the executor and the answer caches stay shared; what is per
  diagram is the shown source, its results, its run/retry counters and its selection.
- Showing a source whose key already has a tab re-shows it in that tab and makes it current;
  a file change re-shows every open diagram of that file (today's behaviour, per tab).
- Closing a diagram tab forgets that diagram (its runs stop mattering; no work for it continues).
- No behaviour of the symbol, changes or modules views changes.

## Review focus

- Two diagram tabs checking at once: results never land in the other tab.
- Closing a tab while its check runs: no error, nothing drawn afterwards.
- A Markdown file with two mermaid blocks shown as two tabs, then edited: both re-show.
- The agent shows with the same name twice: one tab, redrawn.
- Focus: switching tabs changes what `diagram.check`/`diagram.selection` answer for.

---

### Task 1: the plugin holds many diagrams

**Files:** `src/candide/plugins/diagrams.py`; tests `tests/plugins/test_diagrams_plugin.py`.

- [ ] Tests first: two keys shown, each keeps its own boxes/arrows/selection; `focus(key)`
  switches what `check`/`selection`/`current` answer; `show(source, name)` twice with one name
  keeps one key; `show_file(md, 1)` → key `<path>#2`; `forget(key)` drops it and a run finishing
  later for it changes nothing; observers are told which key changed (`observe(callback(key))`).
  Existing tests keep passing (adapt only their calls, not what they assert).
- [ ] Implement: per-diagram state in a small class; the plugin keeps `{key: that}` plus the
  focused key; keep the shared caches, executor and lock.
- [ ] Commit.

### Task 2: diagram tabs in the window

**Files:** new `src/candide/ui/diagram_tab.py` (a tab's `prism.Diagram`, status label, drawing
from the plugin's state for its key; the drawing and click code moves out of
`src/candide/ui/symbol_graph_panel.py`, `diagram_plan`/`diagram_summary` stay pure functions
there or move with it); `src/candide/app.py` (open/focus/close the tab, `_build_document`,
titles, the "Show diagram" command and opening a `.mmd`); tests `tests/ui/`, `tests/test_app.py`.

- [ ] Tests first: opening a `.mmd` opens its file tab and its `◇` tab; showing a second file opens
  a second tab and the first stays; the agent's show opens `◇ agent diagram`; clicking a box in a
  tab selects it for `diagram.selection`; making a tab current focuses it; closing it forgets it;
  the Symbol graph panel's diagram tests move to the tab (keep what they assert).
- [ ] Implement; remove diagram mode from `SymbolGraphPanel`.
- [ ] Commit.

### Task 3: agents and docs

- [ ] `src/candide/agents/preamble.py`'s diagram line and `show`'s docstring mention tabs and
  `name`; adjust `tests/agents/test_preamble.py` if it pins the text. Commit.
