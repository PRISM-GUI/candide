# Module map — design

Date: 2026-12-10. Status: approved in conversation ("sounds good, let's try").

## Why

Candide exists to explore and understand code. The user: "many projections helps, having a map of the
modules (folders) and what uses what at a macro scale helps … we will be building many graphs of the
code to have many different projections." The symbol graph is the first projection (one symbol, its
callers and callees). The module map is the second: folders and files, and which uses which.

## Goals

- See, for one folder, its subfolders and files as cards, and arrows "uses" between them, with how
  many imports each arrow stands for.
- Folders outside it that it uses, or that use it, appear as cards too.
- Double-click a folder to go into it; Back/Forward walk the history (the panel's existing one).
  Double-click a file to open it.
- Agents get the same map over MCP.
- Python and C/C++ first.

## Non-goals

- Nested boxes (folders drawn as boxes opened in place). Needs compound-graph layout in PRISM; later,
  once the drill-down shows what is used.
- External packages (stdlib, site-packages, system headers): only files inside the workspace count.
- Symbol-level detail; the symbol graph does that.

## Anti-goals

- A map that needs a language server to be up, or that is empty for a minute at start.
- A second graph panel: projections share one panel and one card/link plan.

## Approaches (chosen in conversation)

Where the arrows come from:
1. **Chosen:** read imports/includes from the files. Python with `ast`; C/C++ `#include` lines,
   resolved against the including file's folder, then the include folders (`-I`, `-isystem`,
   `-iquote`) of the active build's `compile_commands.json`. Fast, whole project, no server.
2. Language servers (references, document links): slow and partial while indexing (clangd ~70 s on PRISM).
3. External tools (pydeps, clang-scan-deps): one more dependency per language.

How it is shown:
- **A, chosen:** drill-down, one folder at a time, on the existing layered layout (it handles cycles).
- B: nested boxes. Later.

## Design

- **Uses as facts.** Each resolved import is a `Fact(kind="uses", location=<the import line>,
  source="imports", data={"target": <workspace-relative path>})`. Facts are the data layer agents
  already query; the import line lets a link lead back to the code.
- **Extraction is pure** (`core/imports.py`): `python_uses(path, text, roots)` and
  `include_uses(path, text, include_dirs, exists)` return `(line, target)` pairs. Python roots: the
  workspace root and a `src/` folder if present; relative imports resolve from the file's package;
  `import a.b.c` uses the deepest module that is a file (`a/b/c.py` or `a/b/c/__init__.py`).
- **A plugin keeps them current** (`plugins/module_map.py`): scans the workspace's files on a worker
  at start, then rescans each changed file (the workspace's file-change events), honouring the
  workspace's skip rules (venvs, build folders, `.git`). While the first scan runs, answers say
  `partial`.
- **Folder view is pure** (`core/module_map.py`): `folder_view(uses, files, folder)`. Each end of a
  use maps to the child of `folder` that holds it, or, outside `folder`, to the smallest folder that
  holds it but not `folder` (e.g. from `src/candide/ui`, `src/candide/core/x.py` → `src/candide/core`,
  `tests/t.py` → `tests`). Uses inside one child are dropped; a link's weight is the number of import
  lines it stands for. More than `CAP` children: the most-linked shown, the rest as one "+N more" card
  (the panel's existing More pattern).
- **One panel, many projections.** The Symbol graph panel's `Plan` (cards, links, pinned) is the shared
  shape; a link gains a weight. The panel gets a "Module map" entry (menu + command
  `graph.show_modules(folder="")`), history entries `("folder", path)`, and folder/file/outside card
  families with their colours. Card tooltip: the path and its file count.
- **PRISM:** `Diagram::link(from, to, weight = 1)`; the board draws a heavier link thicker
  (e.g. 1 + log2(weight) px, capped). Python `Diagram.link(a, b, weight=1)`.
- **MCP:** `graph.modules(folder)` returns cards and weighted links as data.

## Left to the builder

The exact colours, the cap, the thickness curve, and where the menu entry sits next to the symbol
graph's entries.
