# Rich Consoles Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Candide's four consoles show the tools' own colours and turn every `file:line` into a
link that opens the source.

**Architecture:** PRISM gains the parts every app can use:
- terminal colour styles;
- an ANSI decoder;
- appending to a document with no undo, under a cap;
- link clicks;
- a read-only `log_view` that follows the tail.

Candide asks its tools for colour and strips escapes at the job boundary, so parsers and MCP see
plain text. It finds links with a list of patterns, and shows all four consoles in `log_view`.

**Tech Stack:** C++26 (PRISM, doctest, Meson), nanobind bindings, Python 3.14 (Candide, pytest).

**Spec:** `docs/superpowers/specs/2026-12-07-rich-consoles-design.md` (Candide repo).

## Global Constraints

- Repos: PRISM at `/home/jeandet/Documents/prog/PRSIM`, Candide at `/home/jeandet/Documents/prog/candide`.
  Work on `main` in both. Commit with explicit pathspecs; never `-a`, `add -A`, checkout, stash or
  reset. PRSIM's untracked `uv.lock` is not ours.
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never push.
- Builds and tests run in the laptop container. Run **one** foreground command at a time; never
  background one, and never start a second while one runs.
  - Sync PRISM: `rsync -a --exclude 'builddir*/' --exclude .venv/ --exclude subprojects/ycpp/ --exclude .git/ --exclude .superpowers/ --exclude __pycache__ ./ pc-p-jeandet:prism-box/PRSIM/`
  - Sync Candide: the same rsync, to `prism-box/candide/`. Never `--delete`.
  - PRISM build and tests: `ssh pc-p-jeandet 'podman exec -w /home/coder/PRSIM prism-build bash -lc "ninja -C builddir && meson test -C builddir <names>"' 2>&1 | grep -v squashfs`
  - PRISM Python tests: run from the repo root, as `PYTHONPATH=builddir/python python3 -m pytest python/tests -q`.
  - Candide tests: `ssh pc-p-jeandet 'podman exec -w /home/coder/candide prism-build bash -lc "PYTHONPATH=~/PRSIM/builddir/python:src .cvenv/bin/python -m pytest -q -p no:cacheprovider <paths>"'`
- TDD: write the test, watch it fail for the expected reason, then write the code.
- Run the whole suite of the repo you touched before each commit.
- PRISM style (AGENTS.md):
  - non-template code goes in `src/<module>/*.cpp`;
  - never name a nested namespace bare `detail`;
  - mark a deliberate cut with a `simplify:` comment.
- Only panels ever see escape codes. Problems, test results, MCP text and Copy get plain text.
- The cap is 5000 lines per console (`MAX_LINES`, kept from today).
- The style names below are used verbatim in C++ (enum values) and in Python (strings):
  - `ansi_black`, `ansi_red`, `ansi_green`, `ansi_yellow`, `ansi_blue`, `ansi_magenta`, `ansi_cyan`,
    `ansi_white`;
  - the same eight with `ansi_bright_` in place of `ansi_` (`ansi_bright_black` to
    `ansi_bright_white`);
  - `dim` and `underline`.

## Review Focus

1. **A coloured gcc error must still reach Problems.** If escapes leak into the diagnostics parser,
   Problems goes empty without any error. Pinned in Task 6 by a test with a real colour line.
2. **A colour that spans lines.** A pytest failure block coloured red over several lines must stay
   red on every line. Pinned in Task 2 (decoder state carried) and Task 8 (one decoder per run).
3. **A burst of 20 000 lines.** The UI must not freeze, and the cap must hold. Pinned in Task 3
   (append keeps 5000) and Task 8 (one `append` call per batch, never one per line).
4. **A drag that starts on a link** selects text and opens nothing. Pinned in Task 4.
5. **A link to a missing file** (a generic `x.py:3` match where `x.py` does not exist) is not a
   link. Pinned in Task 7.

---

### Task 1: Terminal colour styles in the themes (PRISM)

**Files:**
- Modify: `include/prism/text/document.hpp` (`enum class Style`)
- Modify: `include/prism/ui/context.hpp` (`Theme`, the four theme functions)
- Modify: `src/text/layout.cpp` (`apply`)
- Modify: `src/text/view.cpp` (`minimap_color`)
- Modify: `src/text/to_markdown.cpp`, when its switch needs the new values
- Test: `tests/test_theme.cpp`, `tests/test_text_layout.cpp`

**Interfaces:**
- Produces:
  - `text::Style` has the 18 new values, appended after `deleted` in the order listed in Global
    Constraints.
  - `ui::Theme` has `std::array<render::Color, 16> terminal`, indexed by the SGR colour number
    (0–7 normal, 8–15 bright).
  - `text::terminal_index(Style) -> std::optional<int>`, declared in `document.hpp`.
  - The Python names come from `enum_label` for free.

- [ ] **Step 1: Write the failing tests.**
  - In `test_theme.cpp`, add "every terminal colour is readable on the text background, in every
    theme". For `classic_dark`, `classic_light`, `modern_dark` and `modern_light`, and for all 16
    entries of `terminal`: the contrast ratio with the editor/text background (the colour the text
    view paints behind text) is at least 3.0. Use the contrast helper the file already uses for
    WCAG.
  - In `test_text_layout.cpp`, add three cases:
    - "an ansi_red span takes the theme's terminal[1]";
    - "dim draws in text_muted";
    - "underline underlines".
- [ ] **Step 2: Run them.** `meson test -C builddir theme text_layout`. Expected: they fail to
  compile (no `terminal`, no `Style::ansi_red`).
- [ ] **Step 3: Implement.**
  - Add the enum values and `terminal_index`.
  - Fill `terminal` in all four themes. The classic and modern variants of one mode may share
    values.
  - In `apply`, an `ansi_*` style sets `l.color = t.terminal[i]`, `dim` sets `l.color = t.text_muted`,
    and `underline` sets `l.underline = true`.
  - In `minimap_color`, `ansi_*` returns `t.terminal[i]`.
- [ ] **Step 4: Run the whole PRISM suite.** `meson test -C builddir`. Expected: all pass.
- [ ] **Step 5: Commit.** Message: `feat(text): terminal colour styles, in every theme`.

### Task 2: ANSI decoder (PRISM)

**Files:**
- Create: `include/prism/text/ansi.hpp`, `src/text/ansi.cpp` (add it to libprism's sources in
  `meson.build`)
- Test: `tests/test_text_ansi.cpp`, registered as `'text_ansi'` in `headless_tests`
  (`tests/meson.build`)

**Interfaces:**
- Consumes: Task 1's styles and `Span`.
- Produces:
  ```cpp
  namespace prism::text {
  struct AnsiLine { std::string text; std::vector<Span> spans; bool operator==(const AnsiLine&) const = default; };
  class AnsiDecoder {   // one per stream: the SGR state carries from line to line
  public:
      AnsiLine line(std::string_view raw);
  };
  }
  ```
  - Spans use the byte offsets of `text`.
  - Bold becomes `Style::strong`, italic `Style::emphasis`, an OSC 8 link `Style::link` with its
    URI as `target`.
  - Adjacent bytes with the same set of styles form one span per style.

- [ ] **Step 1: Write the failing tests**, one `TEST_CASE` each:
  - `"\x1b[31mred\x1b[0m plain"` gives text `"red plain"` and one span `{0, 3, ansi_red}`.
  - `"\x1b[1;91merror:\x1b[0m x"` gives spans `{0,6,strong}` and `{0,6,ansi_bright_red}`, and text
    `"error: x"`.
  - State carries: `line("\x1b[32mA")` then `line("B\x1b[0mC")` gives a second line with text
    `"BC"` and span `{0,1,ansi_green}`.
  - `39` ends the colour only, and keeps bold. `22` ends bold and dim.
  - `38;5;196` maps to `ansi_bright_red`. `38;2;0;0;255` maps to `ansi_bright_blue`. 256-colour
    values 0–15 map directly.
  - Backgrounds `41`, `48;5;20` and `48;2;1;2;3` are consumed and produce no span.
  - OSC 8: `"\x1b]8;;file:///a.c\x1b\\a.c\x1b]8;;\x1b\\"` gives text `"a.c"` and span
    `{0,3,link,"file:///a.c"}`. The BEL terminator (`\x07`) works too.
  - Other CSI sequences (`"\x1b[2K"`, `"\x1b[1A"`) and lone or truncated escapes (`"a\x1b"`,
    `"a\x1b[31"`) are dropped without throwing, and the visible text is kept.
  - `"10%\r50%\r100%"` gives `"100%"`. Styles set before the `\r` still apply after it.
  - A real gcc line, copied from `gcc -fdiagnostics-color=always` output: its text equals the
    plain line `"a.c:1:5: error: expected ';'"`, and it has a span with `ansi_bright_red` over
    `"error"`.
- [ ] **Step 2: Run it.** `meson test -C builddir text_ansi`. Expected: it fails to compile
  (`ansi.hpp` is missing).
- [ ] **Step 3: Implement** `AnsiDecoder::line`. Use a small state machine over the bytes: text,
  ESC, CSI parameters, OSC body.
  - 256-colour 16–231 is the 6×6×6 cube, and 232–255 is the greys. True colour maps to the
    nearest of the 16 standard xterm colours by squared RGB distance.
  - Add `// simplify: no background colour; add when a log needs it.`
- [ ] **Step 4: Run the whole PRISM suite.** Expected: all pass.
- [ ] **Step 5: Commit.** Message: `feat(text): AnsiDecoder, terminal output as text and spans`.

### Task 3: Append and clear, with no undo, under a cap (PRISM)

**Files:**
- Modify: `include/prism/text/document.hpp`, `src/text/document.cpp`
- Modify: `src/text/editor.cpp`, so the caret and selection follow a drop from the top, if they
  don't already through `Change`
- Test: `tests/test_text_document.cpp`, `tests/test_text_editor.cpp`

**Interfaces:**
- Consumes: `AnsiLine` (Task 2).
- Produces:
  - `void Document::append(std::vector<AnsiLine> lines, std::size_t max_lines = 0)` adds one block
    per line, carrying its spans.
    - When the document is the single empty block, the first line replaces it.
    - With `max_lines > 0`, blocks are dropped from the top until `size() <= max_lines`.
    - It records no undo step and keeps the existing history.
    - It emits `Change`s, so views and editors follow.
  - `void Document::clear()` leaves one empty block, records no undo step, and emits a `Change`.

- [ ] **Step 1: Write the failing tests.**
  - "append adds blocks with their spans and no undo step": append two lines, then `undo()`
    changes nothing.
  - "append into an empty document replaces its empty block": `size() == 2` after two lines.
  - "append drops from the top past max_lines": 20 000 lines appended in batches of 100 with
    `max_lines = 5000` gives `size() == 5000`, and the first block's text is `"15000"`.
  - "clear empties without undo".
  - `test_text_editor.cpp`, "a caret in dropped lines moves to the first line; one below shifts
    up": put the caret on block 3 byte 2 and the anchor on block 10, then append with a cap that
    drops 5 blocks. The caret is at `{0,0}` and the anchor at `{5, same byte}`.
- [ ] **Step 2: Run them.** `meson test -C builddir text_document text_editor`. Expected: they fail
  to compile (no `append`).
- [ ] **Step 3: Implement** both functions.
- [ ] **Step 4: Run the whole PRISM suite.** Expected: all pass.
- [ ] **Step 5: Commit.** Message: `feat(text): Document::append and clear, no undo, capped`.

### Task 4: Link clicks, following the tail, and `log_view` (PRISM)

**Files:**
- Modify: `include/prism/text/document.hpp` and `.cpp` (the link-click slot, next to `GutterClick`)
- Modify: `include/prism/text/view.hpp` and `src/text/view.cpp` (`ViewOptions::follow_tail`)
- Modify: `src/text/editor.cpp` (`mouse_button` and pointer moves), `include/prism/text/editor.hpp`
- Modify: `include/prism/app/view_builder.hpp`, `src/app/view_builder.cpp` (`log_view`)
- Modify: `examples/widget_gallery/` (a log entry with coloured lines and a link)
- Create: `doc/widgets/text/log_view.md` (link it from the text widgets index or toctree)
- Test: `tests/test_text_editor.cpp`, `tests/test_text_view.cpp`, `tests/test_pixels.cpp`

**Interfaces:**
- Consumes: `append` (Task 3) and the styles (Task 1).
- Produces:
  - `using LinkClick = std::function<void(const Document&, const std::string& target)>;`
  - `void Document::set_link_click(LinkClick)` and `const LinkClick& link_click() const`.
  - `ViewOptions::follow_tail` (bool, default false). When true, a view scrolled to the bottom
    before an append is at the bottom after it. A view scrolled up stays where it was.
  - `TextHandle ViewBuilder::log_view(text::Document& doc)` is a `text_editor` with:
    - `read_only = true`;
    - `view.family = Mono`, `wrap = false`, `line_numbers = false`, `follow_tail = true`.
  - `log_view` has find (Ctrl+F), as a read-only `code_editor` does. If the `text_editor` node
    lacks find, build `log_view` on the `code_editor` node with the options above.
  - The editor, when a link click is set:
    - a left press and release on the same `Style::link` span, with no drag past the system's
      click slop, calls `link_click` with the span's target and does not move the caret;
    - a drag selects as usual;
    - the pointer is `CursorShape::Hand` (or the existing pointing shape) over a link.

- [ ] **Step 1: Write the failing tests.**
  - "a click on a link calls link_click with its target".
  - "a drag starting on a link selects and calls nothing".
  - "without link_click a link click places the caret".
  - `test_text_view.cpp`: "follow_tail keeps a bottom-scrolled view at the bottom" and "a view
    scrolled up stays put".
  - `test_pixels.cpp`, "a log_view draws an ansi_red span in terminal red and underlines a link":
    the red span's pixels are near `terminal[1]`, and there's an underline row under the link.
    Then reintroduce the bug once (comment out the `ansi_*` case in `apply`) and watch this test
    fail, then restore it.
- [ ] **Step 2: Run them.** `meson test -C builddir text_editor text_view pixels`. Expected: they
  fail to compile (no `set_link_click`, `follow_tail`, `log_view`).
- [ ] **Step 3: Implement**, then add the gallery entry and the docs page. The page has a
  complete C++ example (append lines from an `AnsiDecoder`, set a link click) and a Python one
  (Task 5's names).
- [ ] **Step 4: Run the whole PRISM suite**, then `sphinx-build doc /tmp/prism-doc` with no warnings.
- [ ] **Step 5: Commit.** Message: `feat(text): log_view, link clicks, follow tail`.

### Task 5: Python bindings (PRISM)

**Files:**
- Modify: `python/src/text_bound.hpp` (`BoundDocument`), `python/src/prism_ext.cpp` (defs,
  `AnsiDecoder` class, `vb.log_view`)
- Modify: `python/prism/__init__.py` (the `document()` docstring: append, clear, set_link_click),
  and the `.pyi` stub if there is one
- Test: `python/tests/test_log_view.py` (new)

**Interfaces:**
- Consumes: Tasks 2–4.
- Produces (Python):
  - `prism.AnsiDecoder()` with `.line(raw: str) -> tuple[str, list[tuple]]`, whose spans are
    `(start, end, style_name)` or `(start, end, "link", target)`.
  - `doc.append(lines: list[str | tuple[str, list[tuple]]], max_lines: int = 0)`, with spans in
    the same shapes, from any thread (posted like `set_marks`).
    - An unknown style name raises `ValueError` naming it.
    - An offset past the text raises `ValueError`.
  - `doc.clear()`.
  - `doc.set_link_click(fn)`: `fn(target: str)` runs with the GIL. Errors go through
    `report_python_callback_error`, the same pattern as `set_gutter_click`.
  - `vb.log_view(h, rows=0)`.

- [ ] **Step 1: Write the failing tests:**
  - `test_decoder_returns_text_and_named_spans`: `AnsiDecoder().line("\x1b[31mred\x1b[0m")` returns
    `("red", [(0, 3, "ansi_red")])`.
  - `test_append_then_text`: the document's `.text` is `"a\nb"`.
  - `test_append_rejects_unknown_style`: the error says `ValueError` and contains `"nope"`.
  - `test_append_caps`.
  - `test_link_click_reaches_python`: drive a click on a link in a `log_view` with the existing
    Python test harness for clicks (see how `test_prism_python.py` clicks a gutter). `fn` receives
    the target.
- [ ] **Step 2: Run them.** `ninja -C builddir`, then `PYTHONPATH=builddir/python python3 -m pytest python/tests/test_log_view.py -q`.
  Expected: they fail with `AttributeError` (no `AnsiDecoder`).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the whole PRISM suite and the Python tests.** Expected: all pass.
- [ ] **Step 5: Commit.** Message: `feat(python): AnsiDecoder, document.append/clear/set_link_click, vb.log_view`.

### Task 6: Colour from the tools, plain text past the job (Candide)

**Files:**
- Create: `src/candide/core/ansi.py`, with `strip_ansi(line: str) -> str`. It removes CSI and OSC
  sequences and keeps the text after the last `\r`, as the decoder does.
- Modify: `src/candide/plugins/meson_jobs.py`:
  - `Batcher.add` appends `strip_ansi(line)` to `all`, and keeps the raw line in `_pending`.
  - `COLOUR_ENV` is merged into every `Jobs.run` env, under the caller's own env.
- Modify: `src/candide/dap/session.py`:
  - output chunks are joined into whole lines, keeping a partial tail until its newline or
    session end;
  - `COLOUR_ENV` is merged into the launch arguments' `env`.
- Modify: `src/candide/kernel.py`: `colors="linux"`.
- Test: `tests/core/test_ansi.py`, `tests/plugins/test_meson_jobs.py` (or whichever file tests the
  `Batcher`), `tests/dap/test_dap_session.py`, `tests/plugins/test_compiler_output_real.py` (new)

**Interfaces:**
- Produces:
  - `COLOUR_ENV = {"CLICOLOR_FORCE": "1", "FORCE_COLOR": "1", "PY_COLORS": "1", "PYTHON_COLORS": "1"}`,
    in `meson_jobs.py`.
  - `Finished.lines` are plain. `OutputEvent.lines` stay raw.
- Ruling for the executor: `strip_ansi` lives in Candide's core as a regex, so core doesn't import
  the GUI library. The decoder that colours lines is PRISM's.

- [ ] **Step 1: Write the failing tests:**
  - `test_strip_ansi_removes_sgr_osc8_and_cursor_codes`.
  - `test_batcher_keeps_raw_for_output_and_plain_for_finished`.
  - `test_jobs_pass_colour_env` (a fake runner records `env`).
  - `test_dap_output_chunks_join_into_lines`: chunks `"ab"`, `"c\nd"`, `"\n"` give lines `["abc"]`,
    then `["d"]`.
  - `test_launch_env_has_colour`.
  - End to end, `test_coloured_gcc_error_reaches_problems`. Configure `tests/fixtures/c_project`
    with a syntax error in a temporary copy, and build through the meson plugin with real
    meson, ninja and gcc. Then check:
    - the raw `OutputEvent` lines contain `"\x1b["`;
    - the diagnostics facts contain the error at the right line;
    - the MCP result of `meson.build` contains no `"\x1b"`.
- [ ] **Step 2: Run them.** Expected: they fail. The end-to-end test either finds no colour (no
  env yet) or a fact list emptied by escapes.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the whole Candide suite.** Expected: all pass.
- [ ] **Step 5: Commit.** Message: `feat: tools print in colour; parsers and MCP get plain text`.

### Task 7: Link finders (Candide)

**Files:**
- Create: `src/candide/ui/console_links.py`
- Modify: `src/candide/plugins/compiler_output.py`: expose its line regex as `COMPILER_LINE` for
  reuse (rename `_LINE`)
- Test: `tests/ui/test_console_links.py`

**Interfaces:**
- Produces:
  ```python
  Link = tuple[int, int, str]  # start, end (str indexes into the line), target "path:line:col" (0-based)
  def find_links(text: str, bases: list[pathlib.Path], root: pathlib.Path,
                 exists: Callable[[pathlib.Path], bool] = pathlib.Path.is_file) -> list[Link]
  ```
  - `bases` are tried in order, and the first base under which the file exists wins.
  - The path is workspace-relative when it resolves under `root`, and absolute otherwise. Use
    `os.path.normpath` with no `resolve()`, as `_place` does.
  - Finders are a module-level list, tried in this order:
    1. `COMPILER_LINE`, which covers gcc, clang and Meson.
    2. The Python traceback: `File "(?P<file>[^"]+)", line (?P<line>\d+)`.
    3. pytest: `^(?P<file>[^\s:]+\.py):(?P<line>\d+): `.
    4. Generic: `(?P<file>[\w./-]+\.\w+):(?P<line>\d+)(?::(?P<col>\d+))?`.

    A later finder's match that overlaps an earlier one's is dropped.
  - The link covers the `path:line[:col]` text, or for a traceback, the text from `"` to the line
    number.
  - Offsets are Python `str` indexes. Task 8 converts them to UTF-8 bytes.

- [ ] **Step 1: Write the failing tests**, each with a real sample line:
  - a gcc `../src/a.c:3:5: error:` line with base = the build folder gives target `src/a.c:2:4`;
  - a Meson `meson.build:7:0: ERROR: ...` line;
  - a CPython traceback `File "/ws/pkg/m.py", line 12, in f` gives target `pkg/m.py:11:0`;
  - a pytest `tests/test_x.py:8: AssertionError` line;
  - a generic `see util.py:4` when the file exists; the same with `exists=lambda p: False` gives
    no link;
  - a path outside `root` stays absolute;
  - a gcc line also matched by the generic finder gives one link, not two;
  - the base order: the same relative name under both bases resolves to the first base.
- [ ] **Step 2: Run them.** `pytest tests/ui/test_console_links.py`. Expected: `ModuleNotFoundError`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the whole Candide suite.** Expected: all pass.
- [ ] **Step 5: Commit.** Message: `feat(ui): console link finders`.

### Task 8: The console log model (Candide)

**Files:**
- Create: `src/candide/ui/console_log.py`, which replaces `ui/build_log.py`. Delete that file and
  its tests once nothing imports them.
- Test: `tests/ui/test_console_log.py`

**Interfaces:**
- Consumes: `prism.AnsiDecoder` and `doc.append` (Task 5), and `find_links` (Task 7).
- Produces:
  ```python
  MAX_LINES = 5000
  TONE_STYLE = {"muted": "dim", "error": "ansi_bright_red", "warning": "ansi_bright_yellow"}
  class ConsoleLog:
      def __init__(self, document, bases: Callable[[], list[pathlib.Path]], root: pathlib.Path): ...
      def apply(self, event: OutputEvent) -> None   # start: clear + "$ title" in dim; lines; finish: summary in its tone
      def write(self, raw_lines: list[str], tone: str = "normal") -> None  # Console / Debug Console
      def clear(self) -> None
  ```
  - `apply("start")` creates a fresh `AnsiDecoder` for the run.
  - Every call makes exactly one `document.append(..., max_lines=MAX_LINES)`.
  - Each line's spans are the decoder's plus the link spans, with offsets in UTF-8 bytes.
  - A whole-line tone adds a `(0, len, TONE_STYLE[tone])` span only when the line has no colour
    span of its own.

- [ ] **Step 1: Write the failing tests** with a fake document that records `append` and `clear`
  calls:
  - `test_start_clears_and_writes_the_command_dim`;
  - `test_a_batch_is_one_append`;
  - `test_colour_carries_across_batches_of_one_run`;
  - `test_a_new_run_resets_colour`;
  - `test_link_offsets_are_utf8_bytes`: on `"é a.c:1:1: error: x"`, the link starts at byte 3;
  - `test_finish_tone_styles_the_summary`;
  - `test_error_tone_does_not_override_own_colours`.
- [ ] **Step 2: Run them.** Expected: `ModuleNotFoundError`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the whole Candide suite.** Expected: all pass.
- [ ] **Step 5: Commit.** Message: `feat(ui): ConsoleLog, coloured lines with links`.

### Task 9: The four panels on `log_view` (Candide)

**Files:**
- Modify: `src/candide/app.py`:
  - `build_lines`, `run_lines`, `console_lines` and `debug_console_lines` become
    `prism.document()` fields;
  - `_apply_output`, `_show_log`, `_append_lines` and `_build_line_chosen` become one
    `_open_link(target)` handler;
  - the panel builders and the context menus change.
- Modify: `src/candide/ui/console.py`: `code_lines` and `output_lines` return rows for
  `ConsoleLog.write`, with echo in `dim` and errors in the `error` tone.
- Test: `tests/test_app.py` and the existing panel tests that read `build_lines`.

**Interfaces:**
- Consumes: `ConsoleLog` (Task 8), `vb.log_view` and `doc.set_link_click` (Task 5).
- Threading: each `ConsoleLog` observes `core.output` directly, so decoding and link finding run
  on the thread that writes the output, and `append` posts to the UI. Only the panel reveal goes
  through `_post`. Test: `test_output_is_decoded_off_the_ui_thread` (the fake document records the
  thread of `append`).
- The bases per panel:
  - Build: the active build folder, then the root.
  - Run and Debug Console: the run's cwd, then the root.
  - Console: `os.getcwd()` of the kernel, then the root.
- `_open_link("path:line:col")`:
  - for a relative path, opens the file and puts the caret where today's `_build_line_chosen`
    does (`utf16_to_byte`);
  - for an absolute path, sets `status.value = f"{path} is outside the workspace"`.
- Context menus on all four consoles: "Copy" (the selection), "Copy all" and "Clear". Copy all
  uses the document's `.text`, which is plain.

- [ ] **Step 1: Write the failing tests:**
  - `test_build_output_link_opens_the_file_at_the_line`: feed an `OutputEvent` with a coloured gcc
    line, call the document's link click with the link target, and the editor's caret is there.
  - `test_run_traceback_link_opens_the_file`.
  - `test_copy_all_is_plain_text`.
  - `test_console_traceback_is_coloured_and_linked`: run `1/0` in the Console and wait for the
    result. The document has a span other than `dim`, and a link whose target names `<ipython-`
    is not created, because that file doesn't exist.
- [ ] **Step 2: Run them.** Expected: they fail (`build_lines` is a list).
- [ ] **Step 3: Implement.** Remove `build_log.py`, `BuildLog` and the unused list helpers.
- [ ] **Step 4: Run the whole Candide suite.** Expected: all pass.
- [ ] **Step 5: Commit.** Message: `feat: consoles show colours and link to the source`.

### Task 10: Look at it

**Files:** none, unless what you see shows a bug. A bug found here gets a failing test in the task
that owns the code, then the fix.

- [x] **Step 1:** Build the web gallery (`scripts/build_web_site.sh`), and serve it with COOP/COEP
  headers. Screenshot the log_view entry in dark and light with headless Chromium through
  playwright-core in real time (see memory "Web testing"). Check:
  - the colours are readable;
  - the links are underlined;
  - the text is monospace.
- [x] **Step 2:** Write down, for the user, the three things to try on their machine:
  1. a failing C++ build in Build;
  2. a failing pytest in Build;
  3. a traceback in Run.

  For each, check that the colours show and that a click on the link opens the right line. The
  user is the one looking at the native app.
- [x] **Step 3:** Update the memory files (`candide.md`, and a new `rich-consoles.md` with its
  `MEMORY.md` line). Commit the plan ticks.
