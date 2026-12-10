# Module Map Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A drill-down map of folders and files and which uses which, shown in the Symbol graph panel and offered to agents over MCP.

**Architecture:** Pure extraction (`core/imports.py`) turns a file's text into (line, target) uses; a plugin (`plugins/module_map.py`) scans the workspace into `uses` facts and keeps them current; a pure folder view (`core/module_map.py`) aggregates uses to one folder's children; the existing panel draws that view as a `Plan` with weighted links. PRISM's `Diagram::link` gains a weight drawn as thickness.

**Tech Stack:** Python 3.12+ (`ast`, `json`, `pathlib`), DuckDB facts, PRISM C++26 + nanobind, pytest, doctest.

**Spec:** `docs/superpowers/specs/2026-12-10-module-map-design.md` (candide repo).

## Global Constraints

- Only files inside the workspace count; stdlib, site-packages and system headers are dropped.
- Python files: `.py`, `.pyi`. C/C++ files: `.c .cc .cpp .cxx .h .hh .hpp .hxx .ipp .inl`.
- Files over 2 MB are skipped (same as `MAX_CODE_BYTES` in `ui/symbol_graph_panel.py`).
- Facts: `kind="uses"`, `source="imports"`, `location` = the import line (0-based), `data={"target": <workspace-relative posix path>}`.
- The map never needs a language server.
- Every path in these APIs is workspace-relative, posix (`/`), no leading `./`; the workspace root folder is `""`.
- Builds and tests on Coder only (workspace `prism`), one foreground run at a time; Candide tests against the Coder PRISM build (`PYTHONPATH=~/PRSIM/builddir/python:src`, venv `~/candide/.cvenv`).
- Prerequisite: the tooltip task (PRISM `CardOptions.tooltip`, `Diagram.add(..., tooltip=)`, Candide `Card.tooltip`) is committed first.

## Review Focus

1. A large workspace (PRISM with `subprojects/`, thousands of files): the first scan must not block the UI thread, and venvs/build folders/.git are skipped → Task 4 test "scan runs off the calling thread and skips venv and build folders".
2. A Python file with a syntax error, or bytes that are not UTF-8: no exception, that file just has no uses → Task 2 tests.
3. `src/` layout and relative imports (`from . import x`, `from ..core import y`) resolve to the right file → Task 2 tests.
4. Two folders that import each other: both links kept (a cycle) → Task 3 test.
5. A file deleted or edited after the scan: its old uses go away on the change event → Task 4 test.

---

### Task 1: PRISM — weighted diagram links

**Files:**
- Modify: `PRSIM/include/prism/nodes/diagram.hpp` (`link`), its .cpp in `PRSIM/src/nodes/`, the board's link drawing (find where `DiagramBoard` draws links, `src/app/node_board_parts.hpp` area)
- Modify: `PRSIM/python/src/` Diagram binding (near `.def("add", &PyDiagram::add`)
- Test: `PRSIM/tests/test_diagram.cpp` (or the existing diagram test file), `PRSIM/python/tests/` diagram test

**Interfaces:**
- Produces: C++ `void Diagram::link(CardId from, CardId to, int weight = 1);` and `int Diagram::weight(CardId from, CardId to) const;` (0 when not linked). Python `Diagram.link(a, b, weight=1)`.

- [ ] **Step 1: Failing tests.** C++: linking a pair with weight 5 gives `weight(a,b) == 5`; linking it again with 2 sets 2 (relinking replaces, still one link); default is 1; weight < 1 is stored as 1. Drawing: a link of weight 16 is drawn with a larger stroke width than one of weight 1 (inspect the draw list's line/path command width). Python: `d.link(a, b, weight=3)` is accepted.
- [ ] **Step 2: Run, see them fail** (Coder, `meson test -C builddir <test>`): compile error / assertion.
- [ ] **Step 3: Implement.** Stroke width = base × (1 + log2(weight)), capped at 4× base.
- [ ] **Step 4: GREEN**, full C++ suite and `pytest python/tests` from the PRISM root.
- [ ] **Step 5: Commit** `feat(nodes): a diagram link carries a weight, drawn thicker` (PRISM).

### Task 2: Candide — extracting uses from Python and C/C++ text

**Files:**
- Create: `src/candide/core/imports.py`
- Test: `tests/core/test_imports.py`

**Interfaces:**
- Produces:
  - `python_uses(path: str, text: str, roots: list[str], exists: Callable[[str], bool]) -> list[tuple[int, str]]`
  - `include_uses(path: str, text: str, include_dirs: list[str], exists: Callable[[str], bool]) -> list[tuple[int, str]]`
  - `PYTHON_SUFFIXES`, `CPP_SUFFIXES` (frozensets of the suffixes above)
  - Each pair is (0-based line of the import, workspace-relative target). `exists(p)` says whether workspace-relative file `p` exists.

- [ ] **Step 1: Failing tests** (in-memory `exists` over a set of paths):
  - `import pkg.mod` with roots `["", "src"]` and `src/pkg/mod.py` existing → `[(0, "src/pkg/mod.py")]`.
  - `import pkg.sub` where only `src/pkg/sub/__init__.py` exists → that file.
  - `import pkg.mod.func_name` (no such file) → deepest existing module, `src/pkg/mod.py`.
  - `from pkg import mod` → `src/pkg/mod.py` if it exists, else `src/pkg/__init__.py`.
  - In `src/pkg/a/b.py`: `from . import c` → `src/pkg/a/c.py`; `from ..core import y` → `src/pkg/core/y.py` (or `src/pkg/core/__init__.py`).
  - `import os` (no file) → `[]`. A file with a syntax error → `[]`. An import inside a function counts. Line numbers are 0-based.
  - C++: in `src/a/x.cpp`, `#include "y.hpp"` with `src/a/y.hpp` existing → `(line, "src/a/y.hpp")`; `#include <prism/core/field.hpp>` with include dir `include` and `include/prism/core/field.hpp` existing → that; `#include <vector>` → nothing; `#  include "z.h"` (spaces after `#`) counts; an include inside a `//` comment does not.
- [ ] **Step 2: Run** `pytest tests/core/test_imports.py` → fails (module missing).
- [ ] **Step 3: Implement** with `ast.walk` over `Import`/`ImportFrom` (`level` for relative imports) and a line regex `^\s*#\s*include\s*[<"]([^>"]+)[>"]` for C/C++. Quoted includes try the including file's folder first, then `include_dirs`; angle includes only `include_dirs`.
- [ ] **Step 4: GREEN.**
- [ ] **Step 5: Commit** `feat(core): uses read from Python imports and C/C++ includes`.

### Task 3: Candide — one folder's view of the uses

**Files:**
- Create: `src/candide/core/module_map.py`
- Test: `tests/core/test_module_map.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class Node:
      path: str            # workspace-relative; "" for the root
      kind: str            # "folder" | "file" | "outside" | "more"
      files: int           # files under it (1 for a file)

  @dataclass(frozen=True)
  class FolderView:
      folder: str
      nodes: tuple[Node, ...]
      links: tuple[tuple[int, int, int], ...]   # (from node, to node, weight)

  def folder_view(uses: Iterable[tuple[str, str]], files: Iterable[str], folder: str, cap: int = 24) -> FolderView
  ```
  `uses` are (from file, to file), one per import line.

- [ ] **Step 1: Failing tests** (files `src/c/ui/a.py, src/c/ui/b.py, src/c/core/x.py, src/c/core/y.py, tests/t.py, README.md`):
  - `folder_view([], files, "")` → nodes `src` (folder, 4 files), `tests` (folder, 1), `README.md` (file, 1); no outside nodes; no links.
  - From `"src/c/ui"`: use `src/c/ui/a.py → src/c/core/x.py` gives an outside node `src/c/core` and link (a.py → src/c/core, weight 1); `tests/t.py → src/c/ui/b.py` gives outside node `tests` linked to `b.py`.
  - Two import lines `a.py → x.py`, one `a.py → y.py`, seen from `"src/c"`: one link `ui → core` with weight 3.
  - `ui → core` and `core → ui` both present → both links kept.
  - Uses inside one child (`a.py → b.py` seen from `"src/c"`) → no link.
  - An outside node appears only if linked.
  - `cap=2` with 3 children: the 2 with the most link weight stay; the rest fold into one `Node(folder, "more", <their file count>)` carrying their links (summed).
  - Order is stable: children by name (folders first), outside nodes after, the more-node last.
- [ ] **Step 2: Run** → fails.
- [ ] **Step 3: Implement.** An end inside `folder` maps to its first path part below `folder`; an end outside maps to the smallest folder that holds it but not `folder` (the common prefix with `folder`, plus one more part).
- [ ] **Step 4: GREEN.**
- [ ] **Step 5: Commit** `feat(core): a folder's view of what uses what`.

### Task 4: Candide — the module map plugin

**Files:**
- Create: `src/candide/plugins/module_map.py`
- Modify: `pyproject.toml` (`[project.entry-points."candide.plugins"]`: `module_map = "candide.plugins.module_map:activate"`)
- Test: `tests/plugins/test_module_map.py`

**Interfaces:**
- Consumes: Task 2 `python_uses`, `include_uses`, suffix sets; Task 3 `folder_view`, `FolderView`; `core.facts.replace_source / replace`, `core.workspace.files()`, `core.workspace.observe`, the active build's `compile_commands` (as `plugins/symbol_graph.py:build_dirs` finds the active build folder).
- Produces: `activate(core)` sets `core.module_map = ModuleMapPlugin(core)`, which has:
  - `partial: bool` — True until the first scan ends
  - `uses() -> list[tuple[str, str]]` — from the facts
  - `view(folder: str) -> FolderView`
  - `observe(callback: Callable[[], None]) -> Callable[[], None]` — called (any thread) after a scan or rescan
  - `stop()`
  - command `graph.modules(folder: str = "") -> dict`: `{"folder", "partial", "nodes": [{"path","kind","files"}], "links": [{"from","to","weight"}]}`
  Python roots: `""` plus `"src"` when `src/` exists. Include dirs: every `-I`, `-isystem`, `-iquote` (joined or separate argument) in the active build's `compile_commands.json`, made workspace-relative; dirs outside the workspace dropped; none when there is no build.

- [ ] **Step 1: Failing tests** (tmp workspace, real `Core` as other plugin tests build it):
  - after the scan, `uses()` holds `("src/p/a.py", "src/p/b.py")` for `import p.b` in `a.py`; facts of kind `uses` exist with the import's line.
  - scan runs off the calling thread: `partial` is True right after `activate` while a gate in a monkeypatched read holds it; venv (`pyvenv.cfg`) and `build*/` folders yield no uses.
  - editing `a.py` to drop the import, then firing the workspace change event for it, removes that use; deleting `a.py` removes it too; `observe` callbacks run after each.
  - a `compile_commands.json` with `-Iinclude` makes `#include <x/y.hpp>` resolve to `include/x/y.hpp`.
  - `graph.modules` command returns the dict shape above.
- [ ] **Step 2: Run** → fails.
- [ ] **Step 3: Implement.** One daemon worker thread for the scan, joined in `stop()`; rescans run on the observer's thread. Read with `errors="replace"`; skip files over 2 MB.
- [ ] **Step 4: GREEN**, full Candide suite.
- [ ] **Step 5: Commit** `feat(plugins): module map: uses from imports, kept current, graph.modules`.

### Task 5: Candide — the module map in the graph panel

**Files:**
- Modify: `src/candide/ui/symbol_graph_panel.py`, `src/candide/app.py` (menu entry next to the symbol graph's; Files tree folder context menu "Show in module map", see `ui/context_menus.py`)
- Test: `tests/ui/test_symbol_graph_panel.py` (existing panel tests), `tests/test_app.py` only if a window test exists for the symbol graph menu

**Interfaces:**
- Consumes: Task 4 `core.module_map` (`view`, `partial`, `observe`); Task 1 `Diagram.link(a, b, weight=)`; prerequisite `Card.tooltip`.
- Produces:
  - `Plan.weights: tuple[int, ...] = ()` (parallel to `links`; empty = all 1); `_draw` passes `weight=`.
  - `module_plan(view: FolderView) -> Plan`: one card per node; title = last path part (folders end in `/`; outside nodes show their full path; the more-node `+N more`); subtitle `""`; family `"folder" | "file" | "outside" | "more"` (colours added to `FAMILY_COLORS`); tooltip `"<path> · <files> files"` (a file: just its path); `target` = the `Node`; no pinned cards.
  - `SymbolGraphPanel.show_modules(folder: str = "")`: pushes history `("folder", folder)`, computes the view on the worker, draws with fit; says "Reading imports… the map is partial" while `partial`, and redraws when the plugin's observer fires while a folder is shown.
  - Double-click: folder or outside → `show_modules(node.path)`; file → `open_at(Location(path, Range(Position(0,0), Position(0,0))))`; more → nothing. Back/Forward walk folder entries like the others.
  - Command `graph.show_modules(folder: str = "")` in `register_commands`.

- [ ] **Step 1: Failing tests:** `module_plan` titles/families/tooltips/weights for a small `FolderView`; `show_modules("src")` with a fake plugin draws those cards (spawn runs inline as existing tests do); activating a folder card shows that folder; Back returns to the previous folder; activating a file card calls `open_at` with that path; the command exists.
- [ ] **Step 2: Run** → fails.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: GREEN**, full Candide suite; then look at it in a real window on Coder (Xvfb, as Candide's memory notes describe) on the Candide repo itself, and attach the screenshot path to the report.
- [ ] **Step 5: Commit** `feat(ui): module map in the graph panel`.
