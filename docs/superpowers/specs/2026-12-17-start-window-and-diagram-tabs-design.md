# Start without a folder, and one tab per diagram (design)

Approved by the user on 2026-12-17.

## 1. Start without a folder

**Why.** Starting Candide from a desktop launcher opened whatever folder the launcher ran in. The
user wants to start it, then choose the folder or project.

- `candide` with no argument opens a small start window: **Open Folder…** (the platform's folder
  dialog, `prism.choose_files(kind="folder")`) and the recent folders, newest first.
- Choosing a folder ends the start window's run (`prism.quit()`, new in PRISM: Python had no way
  to close its main window) and the same process becomes `candide <folder>` (`os.execv` of
  `candide_command`, which already handles the AppImage case). One program for the launcher.
- `candide <folder>` (trailing slash included) and `candide <file>` are unchanged. A terminal user
  types `candide .` for the old default.
- Recent folders: a JSON list in `user_settings()` (next to `trusted.json`), at most 10, newest
  first; a folder that no longer exists is not shown. Every folder Candide opens is recorded.
- Approaches: an in-place switch of the workspace was rejected (the window, core and plugins are
  built around one root); a second `prism.run` in one process is untested in PRISM; exec is the
  pattern New Project already uses (a new process per folder).
- Ruling: New Project stays in the main window for now; it is tied to the main window's fields.

## 2. One tab per diagram

**Why.** The Symbol graph panel shows one diagram at a time; showing another replaced it.

- Each diagram is an editor tab, keyed like the diff tabs: `diagram:<path>` for a `.mmd` file,
  `diagram:<path>#<n>` for the n-th mermaid block of a Markdown file, `diagram:agent-<n>` for one
  an agent sends without a file. Titles: "◇ name", "◇ name #n", "◇ agent diagram n".
- Each tab has its own board, checks and status line. Showing the same source again brings its
  tab forward; a saved file re-shows in its tab, as today.
- `diagram.selection()` (the agent's) reads the diagram tab used last.
- The Symbol graph panel keeps symbols, changes and modules only.
- Approaches considered: a switcher inside the panel (no side by side), all diagrams on one board
  (crowded, one status line for many). The user chose tabs.
