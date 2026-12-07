# Rich consoles: colours and jump to source

## Intent

Candide's consoles should look and work like a good IDE's (CLion, VS Code, Qt Creator). Today they
are plain lists of lines:

- each line has one colour for the whole line (normal, muted, error, warning);
- tools run on pipes, so gcc, ninja, pytest and Python print no colours;
- only the Build panel jumps to source, and only for gcc/clang lines.

After this work:

- tools keep their own colours, shown in the theme's palette;
- every `file:line` the tools print is underlined, and a click opens it;
- text can be selected (across lines), copied, and searched with Ctrl+F.

The four consoles are Build (builds and tests), Run (the program's output, also under the
debugger), Console (the IPython prompt), and Debug Console.

## Goals

1. Tool colours: Candide asks the tools for colour, and the consoles decode ANSI SGR escape codes.
2. Links: gcc/clang, Meson, Python tracebacks, pytest, plus any `path:line[:col]` whose file
   exists. A click opens the file at that line and column.
3. Text like an editor's: selection across lines, copy, Ctrl+F, a caret for the keyboard.
4. Same speed as today on a large build, with a cap of 5000 lines (the current one).

## Non-goals

- A terminal emulator: no cursor moves, no clearing the screen, no typing to the program's stdin.
- Colours chosen by the user for each console.
- Folding a build's output by target or step.
- A line-by-line filter (a "show only errors" toggle).

## Anti-goals

- **Escape codes anywhere but a panel.** The Problems list, test results, MCP tools (what an agent
  reads) and "Copy" get plain text. A colour code leaking into the diagnostics parser would empty
  the Problems list silently, which is the worst failure here.
- A UI that freezes on a build printing thousands of lines a second.
- Colours that are unreadable in the light theme.

## Approaches considered

1. **Consoles become read-only text views** (chosen by the user). PRISM's editor already has spans,
   link spans, selection, copy, find and a read-only mode. The work is adding terminal colours,
   link clicks, appending and following the tail. The pieces are general, so other PRISM apps get
   them too.
2. Keep the line lists and give rows coloured spans. Less PRISM work, and the row selection and
   context menus stay. But there is no partial or multi-line selection and no find; those would
   mean a second text view later.
3. Keep one colour per line and only add more link formats. Cheap, but it doesn't look like an IDE.

## Design

### PRISM

1. **Terminal colour styles.** `text::Style` gains the 16 terminal colours (8 normal, 8 bright),
   plus `dim` and `underline`. `strong` already covers bold. Each theme (dark and light) defines
   the 16 colours, tuned to be readable on its background: dark yellow, for example, is unreadable
   on white.
2. **ANSI decoding.** This is a pure function, unit-tested: `text::parse_ansi(line)` returns the
   plain text and its spans (byte offsets into the plain text). It covers:
   - SGR: reset, bold, dim, italic, underline, 30–37, 90–97, 39 (default colour), and
     40–47/100–107 (background colours, ignored).
   - 256 colours and true colour, mapped to the nearest of the 16. `simplify:` until a background
     or full palette is needed.
   - OSC 8 hyperlinks (gcc emits them with `-fdiagnostics-urls`), which become link spans with
     their target.
   - Every other escape sequence, which is dropped.
   - `\r` inside a line (progress bars), where only the text after the last `\r` is kept.

   Python gets it as `prism.parse_ansi(line) -> (text, [(start, end, style)])`.
3. **Appending.** `document.append(lines, max_lines=0)` adds lines at the end:
   - Each line is a `str`, or a `(text, spans)` pair, where a span is `(start, end, style)` or
     `(start, end, "link", target)`.
   - An append is not an undo step.
   - Past `max_lines`, lines are dropped from the top.
   - Like other edits it is posted to the logic thread, so one call carries a whole batch.
   - `document.clear()` empties the document, also without undo.
4. **Following the tail.** A view scrolled to the bottom stays at the bottom while lines are
   appended. A view the user scrolled up stays where it is, as today's `follow_tail` list does.
5. **Link clicks.** `document.set_link_click(fn)`: a click on a link span calls `fn(target)` on
   the UI thread. A drag that starts on a link still selects text. The pointer becomes a hand over
   a link, and a link is drawn underlined. Without a callback, a link is not clickable.
6. **`vb.log_view(h)`**, the console widget. It is a read-only editor showing:
   - monospace text, no line numbers, no wrapping;
   - the tail followed (point 4);
   - selection, copy and Ctrl+F (from the read-only editor).

   It also takes `vb.context_menu(...)` like any widget. Docs page, and an entry in
   `widget_gallery` that shows some coloured output.

### Candide

1. **Asking for colour.** Builds, tests and runs get this environment:
   - `CLICOLOR_FORCE=1`: ninja passes the compiler's colours through, and Meson's
     `b_colorout=always` is already the default.
   - `FORCE_COLOR=1` and `PY_COLORS=1`, for pytest and most Python tools.
   - `PYTHON_COLORS=1`, for Python 3.13+ tracebacks.

   Git and GitHub commands keep `NO_COLOR` (their output is parsed). The IPython console switches
   from `colors="neutral"` to a coloured scheme. Debug Console output gets decoded (the adapter's
   output may carry codes).
2. **Plain text at the boundary.** `Output` events keep the raw lines, and only panels read them.
   Everything that parses or reports output gets lines with the escapes stripped, through one
   shared helper:
   - the job's `all` lines;
   - `compiler_output.diagnostics`;
   - test results;
   - the MCP build log;
   - Copy.

   A test feeds coloured gcc output through the job, and checks the Problems facts and the MCP
   text.
3. **Link finders, as data.** This is a list of `(regex, how to resolve the path)`, tried in order
   on the plain text of a line:
   - gcc/clang/Meson: `path:line:col: (error|warning|note|ERROR|...)`, relative to the build
     folder (today's `compiler_output._LINE`, reused).
   - Python traceback: `File "path", line N`.
   - pytest short form: `path:line: ` at the start of a line, relative to the workspace root.
   - Generic: `path:line[:col]` anywhere, kept only when the resolved file exists.

   The first finder whose match covers a stretch wins. The link target is `path:line:col`, with a
   0-based line and column, like today's `location_of`. A path is tried against these folders in
   order, and the first file that exists wins:
   1. the build folder;
   2. the run's working directory;
   3. the workspace root.

   That needs a `stat`. `simplify:` it's one per candidate link, and a cache when a huge build
   makes it show.
4. **Clicking.** A click goes through today's `_build_line_chosen` logic, moved into one handler
   that all four consoles share:
   - it opens the file and puts the caret at the line and column;
   - a file outside the workspace shows a status message, as today.
5. **Panels.** Build, Run, Console and Debug Console become `vb.log_view` over a document.
   - `BuildLog` keeps building its lines.
   - The start line (`$ meson compile`) and the finish line (done, or failed with its exit code)
     get styles in place of tones: muted becomes `dim`, error becomes the bright red style.
   - The context menus become Copy (the selection), Copy all and Clear.
   - The Console's input field stays below its log view.
6. **Speed.** Appends arrive in the batches the jobs already flush (`_FLUSH_LINES`,
   `_FLUSH_SECONDS`). Decoding and link finding run on the thread that receives the batch, never
   once per line on the UI thread.

## Testing

The symbol graph lesson applies: test with the real tools, and look at the result on screen.

- PRISM, unit tests:
  - `parse_ansi` on gcc's, pytest's and CPython's real output, and on malformed sequences;
  - append with the cap;
  - link click versus a drag;
  - following the tail.
- PRISM, a pixel test: a red span is drawn red, and a link is underlined.
- Candide, unit tests: each link finder, path resolution, and stripping at every boundary in
  point 2.
- Candide end to end, with real tools:
  - a real gcc error under `meson compile` gives a coloured line with a link that opens the right
    place;
  - a real pytest failure and a real Python traceback in Run do the same.
- On screen: a screenshot of each console after a failing build, a failing test and a traceback,
  in both themes, looked at before calling it done.

## Calls made after the builder check

These are the designer's calls, settled without the user.

1. **PRISM first, as usual.** Candide is developed against the PRISM build, through
   `PYTHONPATH=~/PRSIM/builddir/python`. The `prism-gui` pin is raised when PRISM is released.
2. **Colour carries across lines.** Decoding is stateful: `prism.AnsiDecoder()` and
   `.line(raw) -> (text, spans)`, with one decoder per run. That way a colour set on one line and
   reset lines later colours every line in between. The C++ side is `text::AnsiDecoder` with the
   same method.
3. **Debugger output.** The debug session joins DAP `output` chunks into whole lines, keeping a
   partial last line until its newline arrives or the session ends. The colour variables go into
   the launch request's `env`.
4. **Console echo.** An echoed input (`>>> `, `... `) gets the `dim` style, as it gets muted today.
   An error message without its own colours gets the bright red style. Each output line stays one
   line.
5. **Row selection.** Only jump to source and the Build menu's "Copy line" use it today. Links
   replace the first; Copy (the selection) replaces the second.
6. **Path order is per panel.**
   - Build tries the build folder, then the workspace root.
   - Run and Debug Console try the run's working directory, then the root.
   - Console tries the kernel's working directory, then the root.

   A link stores its target already resolved: workspace-relative, or absolute outside the
   workspace. The click handler does not resolve again.
7. **Threading.** The document binding already posts edits to the logic thread from any thread,
   so job and DAP threads call `append` directly.
8. **The cap.** A caret, selection or find highlight inside the dropped lines moves to the new
   first line. Ones below shift up with the text.

## Left to the builder

- The exact RGB values of the 16 colours in each theme. They must be readable; the shades
  themselves are free.
- How PRISM stores appended lines for speed.
- Whether `log_view` is a new builder or a `text_editor` option, as long as Python calls it
  `vb.log_view`.
