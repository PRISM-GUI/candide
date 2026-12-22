# A terminal in PRISM and Candide

2026-12-22. Status: approved the same day, with the process side in PRISM.

## Why

- An IDE needs a shell at hand. Candide has none.
- It is the first step of the Herdr client (`docs/backlog.md`): a Herdr core sends a program's raw
  output, so showing one of its agents takes a real terminal.

Done means: a shell in a Candide panel where vim, htop, less, git's pager, Claude Code and opencode
work as in a desktop terminal, on Linux, macOS and Windows.

Not goals: panes and splits inside the terminal (Candide's tabs and docks do that), a stand-alone
terminal app, the browser and the boards.

## Approaches: what interprets the output

| | For | Against |
|---|---|---|
| **libghostty-vt 1.1 (chosen)** | Complete and tested by Ghostty's users: reflow, scrollback, selection, search, links, key/mouse/paste encoding, images, program status (OSC 7501, what Herdr uses). MIT, stable C ABI since 1.0 (2026-11-06), no dependencies, no threads. | Written in Zig: building it needs the Zig compiler. |
| libvterm | Plain C, easy to build. | Does much less: search, links, key protocol and status would be ours to write. |
| Contour's engine (C++) | Complete, active, Apache 2. | Part of its app: 2.5 MB of source on the project's other libraries; we would keep a fork. |
| lcf::vterm (C++23) | The right shape: small, MIT, no dependencies. | Eight days old, one author. |
| Our own | No dependency. | Months of corner cases, for no gain. |

Tried on Coder (x86_64, version 1.1.0): builds offline from its two archives with the Zig on PyPI
(`ziglang` 0.17); links from C with GCC; adds about 2.5 MB; reads 237 MB/s of coloured lines at
120x40. The build took almost 4 minutes, static and shared together. Built that way it asks for
glibc 2.36, and our Linux wheels promise 2.34: the wheel build must name its target glibc.
Not tried: macOS, Windows, aarch64.

## The parts

**1. PRISM: `prism-terminal`** (option `-Dterminal`, `auto`: off when Zig is not found, so nobody
needs Zig to build PRISM). The wheels turn it on, with Zig from PyPI at build time only.

```python
class Shell(prism.Model):
    term = prism.terminal()

    def view(self, vb):
        vb.terminal(self.term)

term.feed(data)              # what the program printed; from any thread
term.on_input(write)         # bytes to send: keys, mouse, paste, the terminal's own answers
term.on_resize(resize)       # columns, rows
term.on_status(changed)      # OSC 7501: working, blocked, done...
term.title, term.text(), term.clear()
```

`term.run(["bash"], cwd=folder, env=...)` starts a local program in it: `io::Pty` in `prism-io`, a pseudo
terminal on Linux and macOS, ConPTY on Windows. The terminal itself knows no process: `run`, a Herdr core,
a serial port or a test feeds it the same way. In C++: `term::Terminal` and `vb.terminal(term)`.
PRISM's own class hides the library, so it can be replaced without touching an app.

- The emulator lives on the logic thread; `feed` queues. Each turn reads a bounded amount, so `yes`
  cannot freeze the window, and `feed` makes its caller wait when the queue is full.
- Drawing: one row is one cached piece; only rows that changed are drawn again. Runs of one style are
  one text command, wide and odd characters get their own cell, box-drawing characters are drawn as
  shapes so that lines join. Colours are the theme's sixteen (`Theme::terminal`), plus 256 and RGB.
- Mouse: selection, double and triple click, wheel, links on Ctrl+click. A program that asked for the
  mouse gets it; Shift keeps it for the selection.
- Find: the find bar the editors have, over the scrollback.

**2. Keys.** While the terminal has the focus it gets every key, Ctrl+C, Ctrl+W, Tab and Esc
included. The app keeps a short list: copy and paste (Ctrl+Shift+C/V), the command palette
(Ctrl+Shift+P) and the key that shows or hides the terminal (Ctrl+`). On a Mac, Cmd stays the app's.
PRISM gets a way for a focused widget to keep its keys, with the app's exceptions as a list.

**3. Candide: the Terminal panel.** Tabs of shells, in the project's folder, with the project's Python
environment active as in Run. New, rename, close (asks when something still runs), restart. File names
with a line number open in the editor, as in the consoles. Closing Candide ends the shells, asking
when something still runs. The process side is PRISM's `run`.

## Safety

- What a program prints is untrusted. It may not read the clipboard, name files to show as images, or
  type an answer of its own choosing: only the emulator's standard answers go back.
- A program may set the clipboard, as in most terminals, and Candide says so in the status bar.
- Pasting several lines into a shell that would run them at once asks first.
- No shell starts by itself when a folder opens. Agents get no command that types in a terminal.

## Steps, each with its tests

1. The build: two wraps (sources, their dependencies) built with Zig on Linux and macOS, Ghostty's
   prebuilt files on Windows; Zig in the wheel builds. First, because it is the only real risk.
2. The widget in PRISM: feed, draw, keys, resize, scroll, selection; pixel tests; a manual page.
3. The panel in Candide on Linux and macOS.
4. Windows.
5. Mouse for programs, find, images.

If step 1 fails on one platform, that platform ships without a terminal and says so in the panel.

## My calls, to check

- The wheels get about 2.5 MB bigger, and each wheel build a few minutes longer.
- Images come last, and only if they are cheap by then.
- prism-gui 0.1.16 and Candide 0.0.13 do not wait for this.

## State (2026-12-22, evening)

Steps 1 to 3 are built and tested on Linux x86-64 only. Not built yet on macOS, aarch64, or as a wheel.
Left: Windows, find, images, and asking before Candide itself closes on a busy shell (a PRISM window
cannot refuse to close yet). Relative file names are looked for in the project's folder, not in the
folder the shell moved to.
