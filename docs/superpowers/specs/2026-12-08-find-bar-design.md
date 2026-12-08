# Find bar and shared fuzzy matching — design

Date: 2026-12-08. Repos: PRISM (most of the work) and Candide (menus, and dropping its own matchers).

## Why

Candide should feel like a good IDE. Today it can search across files (the "%" query in quick open)
but not inside the open file or a console: there is no Ctrl+F anywhere. PRISM has the pieces
(`text::find_all`, `find_next`, `replace_all`, view highlights) but its docs say find in an editor
or a log is "the app's" job, so every app would build its own bar.

Fuzzy matching has the same problem. PRISM has `text::fuzzy_score`, used only by code completion.
Candide re-implements a plain subsequence test in Python three times (quick open, symbols, command
palette). Qt has no fuzzy matching at all. The user's ruling: put as much as possible in PRISM, and
make fuzzy matching built in, so no app has to write its own.

## Goals

1. **A find bar built into PRISM's text widgets**: `code_editor`, `text_editor` and `log_view` get
   it with no app code. (Read-only `code_editor` and `log_view`: find only.)
2. **One fuzzy matcher in PRISM**, better than today's, used by the find bar, the table and tree
   filter boxes, code completion, and exposed to Python as a ranking function.
3. **Candide** uses all of it: Edit menu entries, and its three Python matchers replaced by PRISM's.

## Non-goals

- Regex search (neither search has it today; a later step for both).
- Multi-line needles, Unicode case folding (the `simplify:` in `text/find.hpp` stands).
- Find in a `text_view` (a read-only page of prose: no keyboard focus story yet). Later if asked.
- Changing Candide's find-in-files (`%` query); it keeps its own line search.

## Anti-goals

- A find bar that steals keys the editor needs: Ctrl+F opens it only while the text widget has focus.
- Fuzzy on by default in a find bar: find and replace are about exact text.
- A replace that touches fuzzy matches: replace is disabled while fuzzy is on.

## Approaches considered

1. **In PRISM, inside the text widgets** (chosen by the user). Every editor and log gets the bar, the
   way tables got their filter box (`TableBuilder::filter()`, Ctrl+F). Candide only adds menu entries.
2. In Candide, in Python: a box above each editor and console. PRISM would still need new bindings
   (highlights are not exposed to Python, nor selecting a range), more code in total, and other PRISM
   apps get nothing.

## The find bar (PRISM)

What the user sees, at the top right of the text widget, over the text (VS Code's place), one or
two rows:

```
 [ query______________ ] [Aa] [ab] [~]  3 of 12  [↑] [↓] [×]
 [ replacement________ ] [Replace] [Replace all]          (Ctrl+H, editable editors only)
```

`Aa` match case, `ab` whole word, `~` fuzzy. Each toggle is a button that shows its state.

Behavior:

- **Ctrl+F** (Cmd+F on macOS: PRISM's `mods::shortcut`) while the widget has focus opens the bar and
  focuses the query. A selection within one line becomes the query and is selected in the box. Ctrl+F
  with the bar already open selects the query text again.
- **Ctrl+H** opens it with the replace row (editable editors only; elsewhere it is Ctrl+F).
- Typing updates the matches at once: every match is highlighted (`theme.text_match`), the current
  one is selected in the text and scrolled into view. The count reads "3 of 12", "No results" when
  none, nothing when the query is empty.
- The **current match** is the first at or after the caret when the search starts (like
  `find_next`), so the view does not jump to the top.
- **Enter / F3 / ↓**: next match; **Shift+Enter / Shift+F3 / ↑**: previous. Both wrap around.
  F3 and Shift+F3 also work from the text while the bar is open.
- **Escape** (in the bar or the text) closes the bar, clears the highlights and gives the focus back
  to the text with the current match left selected.
- **Edits while open** (typing in the text, or new lines appended to a log): the matches are found
  again. In a log that follows its tail, new matches are counted but the current match stays put.
- **Replace** replaces the current match and goes to the next. **Replace all**: every match, one undo
  step (`text::replace_all`). The replacement holds no line break (as `replace_all` refuses today).
  Both are disabled while fuzzy is on, and in read-only widgets the row does not exist.
- The toggles and the query stay as they were when the bar is opened again (per widget).
- App control: `TextHandle::find(...)` options to set the starting toggles (e.g. start fuzzy), and
  Python `doc`/handle access to open the bar with a query (so a menu entry can do what Ctrl+F does
  for the focused editor). The exact API is left to the builder, following the table filter's
  `filter()` / `filter(Field<std::string>&)` shape.

Large documents: a search runs over the whole document on each keystroke. `find_all` is
Boyer-Moore-Horspool per block; measure on a 100k-line document (perf_lab). If a keystroke takes
more than one frame, cap the matches counted (e.g. "10000+") with a `simplify:`.

## Fuzzy matching (PRISM)

**The matcher.** Replace the greedy `fuzzy_score` with an fzf-style best alignment (dynamic
programming over the query and the candidate), keeping today's scoring rules: start of the text
beats start of a later word (`_`, `-`, `/`, `.`, space, camelCase) beats inside a word; consecutive
letters and the same case score more. It also returns **which characters matched**, so a list can
bold them. The current tests of `fuzzy_score` and completion keep passing (completion ranks the same
or better). Lives in `text/` (a new `fuzzy.hpp`, moved out of `complete.hpp`) and stays pure.

**In a document** (the find bar's `Fuzzy` toggle): approximate string matching with Levenshtein
distance, the standard text fuzzy search of agrep and fuse.js: the **Bitap algorithm** in Wu and
Manber's form (bit-parallel, k errors: substitution, insertion, deletion). Links:
https://en.wikipedia.org/wiki/Bitap_algorithm and Wu & Manber, "Fast text searching allowing
errors", CACM 1992. Errors allowed by query length in characters: 1-3 letters 0, 4-7 letters 1,
8 or more 2. Case-insensitive; a match stays inside one line; where matches overlap the one with the
fewest errors is kept, then the longest. A query over 63 bytes is searched exactly. Next and
previous follow document order (no ranking). Letters-in-order matching (above) stays for lists.

*Note, 2026-12-08: the user ruled this after the first rule (whole words whose fzf-style score passed
a per-letter threshold) proved useless: it found almost nothing in ordinary text. "Just implement
some standard known algorithms."*

**In filter boxes** (tables and trees): a `~` toggle in the box. Off: today's rule (every typed
word in some shown column). On: a row is kept when every typed word fuzzy-matches some shown column.
Rows keep their sort order (no re-ranking: the user chose a sort). Starts off; the app can start it
on (`filter(fuzzy=true)` / Python `filter=True, fuzzy=True` or similar).

**For Python lists**: `prism.fuzzy_rank(candidates, query, limit=...)` returns the matching
candidates best first, each with the positions matched. Candidates are strings; an optional key
function (like `sorted`) for objects. An empty query returns them in the given order. Runs in C++
(a quick open over tens of thousands of paths must stay fast).

## Candide

- Edit menu: Find (Ctrl+F), Replace (Ctrl+H), Find Next (F3), Find Previous (Shift+F3). They act on
  the focused text widget; the keys themselves are PRISM's, the menu only shows and triggers them.
- Quick open, symbols and the palette rank with `prism.fuzzy_rank`; `is_subsequence` and its sort
  keys go. Quick open keeps its own rules on top where they matter (recent files first on an empty
  query; a file name match before a folder match, if the fuzzy score alone does not already do it).
- The consoles (Build, Run, Console, Debug Console, Wraps log) get find for free via `log_view`.

## Tests (TDD, both repos)

- PRISM C++: the matcher (alignment beats greedy on "ab"/"xa_ab"; positions; word starts; case),
  typo-tolerant (Bitap) search in a document, the bar's keys (open, type, next/previous wrap, Escape restores focus and
  selection, Ctrl+H only when editable, replace one, replace all one undo step, disabled when fuzzy),
  the count text, matches refreshed after an edit and after an append, table/tree filter fuzzy on/off.
- A pixel test: the current match and the other matches are drawn, the bar does not cover the caret's
  line when it can avoid it.
- PRISM Python: `fuzzy_rank` order, positions, key function, empty query; the filter fuzzy flag.
- Candide: menu entries reach the focused editor; quick open/symbols/palette rankings with
  `fuzzy_rank` (existing tests keep passing or are updated where the new order is better).
- Look at it: the web demo (widget gallery) and Candide, per AGENTS.md: passing tests are not enough.

## Calls made after the builder check (the designer's, not the user's)

1. **The bar is part of the text widget**: a child of its node, one implementation shared by
   `code_editor`, `text_editor` and `log_view`, so it works wherever the widget is (dock panels,
   auto-hide side bars, the web page). Not a popup: it stays while the user clicks in the text.
   F3/Shift+F3/Escape in the text go to the bar while it is open.
2. **Keys win over menus**: Ctrl+F, Ctrl+H, F3 are handled by the focused text widget, as Ctrl+Z is
   today. Candide's Edit menu entries show the shortcuts and, when clicked, act on the **current
   editor** (the file in the editor area) through a Python call on its document, e.g.
   `doc.open_find(query=None, replace=False)`, which opens the bar on the view showing that document.
   Consoles get find through the keys only.
3. **Order of work**: the matcher, then the find bar, then fuzzy in filter boxes, then `fuzzy_rank`
   and Candide. Each is its own milestone with green tests; all are in scope.
4. **The fuzzy threshold** is judged on real code: tests run word-fuzzy over a few real source files
   from the repo with typical queries and pin what must and must not match; then a look in Candide.
5. **Quick-open order may change** where the fuzzy score is better. Kept exactly: recent files
   first on an empty query. A match in the file name should beat one spread over folders; `/` counts
   as a word start, which should give that; Candide adds its own sort only if a test shows otherwise.
6. **`fuzzy_rank` returns a list of `(item, positions)`**, positions as Python string indices (code
   points), mapped from UTF-8 in the binding. Bolding the matched letters in Candide's lists is not in
   this work; the positions are there for it later.
7. **Shared documents**: replace and replace all go through `Document::replace` / `replace_each`,
   which shared (CRDT) documents already sync; nothing new there.

## Left to the builder

The exact C++ and Python API names, the bar's drawing (reuse the table filter box's text field and
the toolbar's tonal buttons), the fuzzy threshold, where in the widget tree the bar's state lives,
and the docs pages (the text widgets' pages, the table/tree filter pages, a short fuzzy section).
