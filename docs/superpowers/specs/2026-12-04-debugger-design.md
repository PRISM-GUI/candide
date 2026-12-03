# A basic debugger in Candide

Status: approved in shape by the user (2026-12-04 00:17: "sounds good, do both during the night").

## Why

Candide can build, test and (soon) run, but not debug. The user asked for "even a basic shape".

## Goals

- Breakpoints set by clicking the editor's gutter (a red dot), kept per file while Candide runs.
- Debug File (Python) and Debug Target (a Meson executable target, C/C++).
- Continue, Step Over, Step Into, Step Out, Pause, Stop.
- The paused line highlighted in its editor (the file opened if needed).
- A Debug panel: the call stack (pick a frame) and the selected frame's variables (expandable
  one level at a time, through DAP `variables` references).
- The program's output in the Run panel.

Non-goals for this first version: watch expressions, conditional and log breakpoints, a debug
console (REPL), attaching to a running process, multi-threaded stepping beyond "the stopped
thread", breakpoints saved across restarts.

Anti-goals: debugger-specific code paths in the UI (everything goes through one DAP client); a
blocking UI (all DAP traffic off the logic thread, results posted back like the LSP client does).

## Approach: one Debug Adapter Protocol client

The Debug Adapter Protocol (DAP) is to debuggers what LSP is to language servers: JSON messages
with a `Content-Length` header over stdio. One client covers every language; the adapter is data:

| Language | Adapter | Launch |
|---|---|---|
| Python | debugpy (`python -m debugpy.adapter`), pip-installable: the language-server installer's tools venv installs it on demand | `{"type": "python", "request": "launch", "program": path, "cwd": root, "python": project python, "justMyCode": true}` |
| C/C++ | `lldb-dap` (LLVM ≥ 18; older: `lldb-vscode`) or `gdb --interpreter=dap` (gdb ≥ 14), first found | `{"request": "launch", "program": exe, "cwd": build folder}` |

The adapters go in the language files (`[[debuggers]]`, like `[[servers]]`, first found wins;
`install` recipe for debugpy).

Alternatives considered: driving gdb/MI or pdb directly (one integration per debugger, no Python
and C++ in one shape); a DAP library (none maintained that fits; the protocol needs a small
client only).

## Shape

- `src/candide/dap/` — `client.py`: framing, requests with futures, events dispatched to
  observers (mirror `src/candide/lsp/` where it makes sense; reuse its framing if it is generic).
  `session.py`: the debug session state machine (initialize → launch → setBreakpoints per file →
  configurationDone → stopped/continued/exited/terminated), the stack and variables requests.
- `src/candide/core/breakpoints.py` — breakpoints per path (pure data, observers), toggled by the
  gutter click and by a command `debug.toggle_breakpoint`.
- `src/candide/ui/debug_panel.py` — the stack and variables as PRISM tree sources.
- `app.py` — the gutter click (PRISM: see below), the Debug menu (Debug File, Debug Target…,
  Continue F5? — use the JetBrains set for consistency with Run: Shift+F9 Debug Again, F9 resume,
  F8 step over, F7 step into, Shift+F8 step out, Ctrl+F2 stop), the paused-line highlight.
- PRISM: a click on the code editor's gutter reported to Python with its line
  (`Document.set_gutter_click(fn(block))`, next to the new `set_gutter_hover`), and breakpoint
  dots drawn in the gutter (`Document.set_gutter_marks(list of (block, kind))` or the existing
  diagnostic-dot mechanism if it can carry a "breakpoint" kind), and a current-line highlight if
  none exists (check `View`/code editor for one; a "paused line" background).

## Tests

- DAP client against a fake adapter (a small Python script speaking DAP over stdio, in tests),
  like the LSP tests' fake servers: initialize, launch, setBreakpoints, a `stopped` event, stack,
  variables, continue, `terminated`.
- One real end-to-end test with debugpy when it is installed (skipped otherwise): a two-line
  script, a breakpoint on line 2, the session stops there with a variable visible.
- Breakpoints model; the panel sources; PRISM gutter click/marks tests in PRISM.

## Left to the builder

Exact panel layout; how the paused line is highlighted (PRISM's existing selection/line
highlight if it fits); whether lldb-dap or gdb is tried first (lldb-dap on macOS, gdb on Linux).
