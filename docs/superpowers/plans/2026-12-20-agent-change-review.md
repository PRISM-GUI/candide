# Agent Change Review Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Review a worktree agent session's changes one by one (Keep, Drop, edit first), shown as tracked changes with the removed lines drawn struck through in the editor.

**Architecture:** PRISM gains *phantom lines* on `text::Document` (read-only rows drawn above a block, following edits) with clickable header words, and a background tint for changed lines; both bound in Python. Candide computes the changes from git (`git diff -U0` base → agent's worktree), keeps or drops one hunk with `git apply`, and shows each file in a review tab.

**Tech Stack:** PRISM C++26 (doctest, `tests/test_pixels.cpp`), nanobind (`python/src/prism_ext.cpp`, `text_bound.hpp`), Candide Python 3.12+ (pytest), git.

**Spec:** `docs/superpowers/specs/2026-12-20-agent-change-review-design.md` (candide repo).

## Global Constraints

- Worktree sessions only; folder sessions are out (user ruling).
- A kept change never overwrites the user's own edits: a hunk that applies neither way is a **conflict**; Keep refuses it with "you changed these lines too".
- A dropped change must not come back with a later Merge (Drop edits the worktree file; Merge already commits worktree edits first).
- Nothing is applied to a user file that is open with unsaved edits (`window._modified` holds those paths).
- Candide's git calls go through `candide.plugins.git.Git` (`Git(path)._run([...])`), which adds `-c core.fsmonitor=false`.
- Review tab key: `review:<session>:<path>`; title "⇄ name". Header words: `Keep`, `Drop`; a conflict's header: `conflict`, `Drop`.
- Pure logic (hunk parsing, phantom layout, hunk at a block) is tested without a window.
- PRISM: phantom lines are not part of the text: caret, selection, copy, find and line numbers skip them.
- Builds and tests run on Coder workspace `prism` (`. ~/.config/lpp-coder/env`), one build or test run at a time, in the foreground. PRISM: `ninja -C builddir && meson test -C builddir`; PRISM Python tests from the repo root: `pytest python/tests`. Candide: `cd ~/candide && PYTHONPATH=~/PRSIM/builddir/python .cvenv/bin/python -m pytest -q`.
- Never push. Commit with explicit pathspecs; never `git add -A`, stash, checkout or reset.

## Review Focus

1. The user edited the same lines after the agent started → the hunk shows as a conflict and Keep changes nothing (Task 5 test `test_keep_refuses_a_conflict`).
2. A file with no newline at its end (git's `\ No newline at end of file`) → parsed, kept and dropped byte-exact (Task 5 test `test_no_newline_at_end_round_trips`).
3. A deletion at the very end of a file, or of the whole file → the removed lines are anchored after the last block and drawn there (Task 1 test `test_phantom_after_last_block`, Task 6 test `test_deletion_at_end_anchors_after_last_block`).
4. The agent writes the file while the review tab is open → after its turn the tab and the list refresh; Drop during the turn is refused (Task 8 test `test_drop_refused_while_agent_works`).
5. The user types above a change in the review tab → the struck-through lines and the header move with their block (Task 1 test `test_phantoms_follow_edits`).

---

## Part 1: PRISM (repo `/home/jeandet/Documents/prog/PRSIM`)

### Task 1: Phantom lines on the Document

**Files:**
- Modify: `include/prism/text/document.hpp` (next to `LineNote`, ~line 134; members ~386), `src/text/document.cpp` (edit shifting ~line 124-160, setters ~590-615)
- Test: `tests/test_text_document.cpp`

**Interfaces:**
- Produces:
  ```cpp
  enum class PhantomKind : std::uint8_t { removed, header };
  struct PhantomLine {
      std::size_t block = 0;              // drawn above this block; == block_count() means after the last
      PhantomKind kind = PhantomKind::removed;
      std::vector<std::string> rows;      // removed: one entry per removed line; header: its words
      std::int64_t tag = 0;               // the app's id, returned on a click
      bool operator==(const PhantomLine&) const = default;
  };
  void Document::set_phantom_lines(std::vector<PhantomLine>);
  const std::vector<PhantomLine>& Document::phantom_lines() const;
  ```
  Several phantoms on one block draw in the order given.

- [ ] **Step 1: Write failing tests** `set_phantom_lines stores them`, `test_phantoms_follow_edits` (insert a line above block 3 → phantom on 3 moves to 4; edit inside block 3 → stays), `deleting a phantom's block moves it to the block that took its place`, `test_phantom_after_last_block` (block == block_count() survives an append at the end: stays after the last block).
- [ ] **Step 2: Run** `meson test -C builddir text_document` — Expected: FAIL (no `set_phantom_lines`).
- [ ] **Step 3: Implement** the type and setters; shift phantoms in the same edit path as `shifted_gutter_marks` (same survivor rule). Setting equal phantoms is a no-op; a change marks the document for redraw as `set_line_notes` does.
- [ ] **Step 4: Run** the same — Expected: PASS.
- [ ] **Step 5: Commit** `feat(text): phantom lines, read-only rows shown above a block`.

### Task 2: The view lays out, draws and skips phantom lines

**Files:**
- Modify: `include/prism/text/view.hpp` (`layout`, `block_top` ~199-207, `hit` ~110), `src/text/view.cpp` (draw loop ~268-304, new `draw_phantoms`), `src/text/editor.cpp` (caret up/down)
- Test: `tests/test_text_view.cpp`, `tests/test_text_editor.cpp`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  ```cpp
  struct PhantomHit { std::int64_t tag; std::size_t word; };   // word: index in PhantomLine::rows
  std::optional<PhantomHit> View::phantom_at(core::Point p);     // a header word under p, else nullopt
  ```
  A block's height includes the phantom rows above it (one line height per removed row, one per header), so `block_top`, scrolling and `hit` account for them. `hit` on a phantom row answers the start of its block. A header's words are drawn left to right from the text's left edge, separated by "  ·  ", in the muted note colour at the UI's small size; a removed row is drawn in the theme's deleted colour, struck through, on a pale deleted background, not syntax coloured, with no line number.

- [ ] **Step 1: Write failing tests** in `test_text_view.cpp`: `block_top grows by the phantom rows above`, `hit on a phantom row gives its block's start`, `phantom_at finds a header word and not a removed row`, the same three with `wrap = false`; in `test_text_editor.cpp`: `Down from the line above a phantom goes to the next real line`, `copy of a selection across phantoms holds only real text`.
- [ ] **Step 2: Run** `meson test -C builddir text_view text_editor` — Expected: FAIL.
- [ ] **Step 3: Implement**: phantom height added where the block's layout height is taken (keep `heights_` the single source of block tops; invalidate the block's entry when phantoms change); `draw_phantoms` before the block's text; `phantom_at` from the same geometry. Find already searches the document text only: verify, no change expected.
- [ ] **Step 4: Run** the same, then the whole suite — Expected: PASS, no other failure.
- [ ] **Step 5: Commit** `feat(text): the view lays out and draws phantom lines`.

### Task 3: Line tint and pixel proof

**Files:**
- Modify: `include/prism/text/document.hpp`, `src/text/document.cpp`, `src/text/view.cpp` (`draw_line_changes` ~411)
- Test: `tests/test_pixels.cpp`

**Interfaces:**
- Produces: `void Document::set_line_changes(std::vector<LineChange> changes, bool tint = false);` `bool Document::line_changes_tinted() const;` With tint, added and modified blocks get a pale full-width background in their bar's colour (bars unchanged).

- [ ] **Step 1: Write failing pixel tests** (1x and 2x, default theme): `a removed phantom row is drawn between two real lines` (the rows between line 1 and line 2 hold the deleted colour; line 2 moved down by one line height), `a tinted added line has a background, an untinted one has none`.
- [ ] **Step 2: Run** `meson test -C builddir pixels` — Expected: FAIL (no phantom drawing, no tint).
- [ ] **Step 3: Implement** the tint.
- [ ] **Step 4: Run** `meson test -C builddir` — Expected: all pass.
- [ ] **Step 5: Commit** `feat(text): tint changed lines; pixel tests for phantom lines`.

### Task 4: Clicks and the Python binding

**Files:**
- Modify: `include/prism/text/document.hpp` (a click handler like `set_gutter_click`), the code editor's mouse handling where `gutter_click` is dispatched, `python/src/text_bound.hpp`, `python/src/prism_ext.cpp` (~483 and ~540), `doc/` page of the code editor (find it with `grep -rl set_line_notes doc/`)
- Test: `tests/test_text_editor.cpp`, `python/tests/test_prism_python.py`

**Interfaces:**
- Consumes: Tasks 1-3.
- Produces (Python):
  - `doc.set_phantom_lines([(block, "removed" | "header", [str, ...], tag)])` — ValueError on another kind. Any thread: posted.
  - `doc.phantom_lines` → the same tuples after edits moved them.
  - `doc.set_phantom_click(fn)` — `fn(tag, word)` on the logic thread, `word` the clicked string.
  - `doc.set_line_changes(changes, tint=False)`.
  - C++: `Document::set_phantom_click(std::function<void(std::int64_t, std::size_t)>)`; a press on a header word calls it and does not move the caret.

- [ ] **Step 1: Write failing tests**: C++ `a click on a header word calls the phantom click with its tag and word`; Python `test_phantom_lines_round_trip`, `test_phantom_lines_follow_an_edit`, `test_phantom_click_reports_the_word` (use the existing headless click helper the gutter-click test uses), `test_set_line_changes_tint`.
- [ ] **Step 2: Run** `meson test -C builddir text_editor` and `pytest python/tests -k "phantom or tint"` — Expected: FAIL.
- [ ] **Step 3: Implement**; docstrings in the style of `set_line_notes`; a short section with a complete example in the code editor's doc page.
- [ ] **Step 4: Run** the full PRISM suite, then `pytest python/tests` — Expected: all pass.
- [ ] **Step 5: Commit** `feat(python): phantom lines, phantom clicks and tinted line changes`.

## Part 2: Candide (repo `/home/jeandet/Documents/prog/candide`), against the local PRISM build

### Task 5: Changes, Keep and Drop from git

**Files:**
- Create: `src/candide/agents/review.py`
- Test: `tests/agents/test_review.py` (real git repos in `tmp_path`, as `tests/agents/` worktree tests do; init with `-b main`)

**Interfaces:**
- Consumes: `candide.agents.worktree.AgentWorktree`, `worktree.changed_files`, `Git`.
- Produces:
  ```python
  @dataclass(frozen=True)
  class Hunk:
      path: str            # relative to the workspace root
      old_start: int; old_count: int; new_start: int; new_count: int   # as in the @@ line
      removed: tuple[str, ...]; added: tuple[str, ...]                  # line texts without "\n"
      patch: str           # a complete one-hunk patch (headers + this hunk), for git apply

  @dataclass(frozen=True)
  class FileChanges:
      path: str
      kind: str            # "modified" | "new" | "deleted" | "binary"
      hunks: tuple[Hunk, ...]
      conflicts: frozenset[int]   # indexes in hunks that apply neither way

  def parse_hunks(diff: str) -> list[tuple[str, str, list[Hunk]]]   # (path, kind, hunks), pure
  def changes(root: Path, wt: AgentWorktree) -> list[FileChanges]   # pending + conflicts; kept ones left out
  def keep(root: Path, wt: AgentWorktree, hunk: Hunk) -> tuple[bool, str]
  def drop(root: Path, wt: AgentWorktree, hunk: Hunk) -> tuple[bool, str]
  def keep_all(root: Path, wt: AgentWorktree) -> tuple[int, list[str]]   # (kept count, conflict paths)
  ```
  The agent's version is the worktree's working tree: `git diff -U0 --no-renames --no-ext-diff --no-textconv <base>` run in the worktree, `<base>` = `git merge-base HEAD <wt.branch>` in the root; untracked files from `git ls-files --others --exclude-standard` in the worktree, each a "new" file of one hunk. State per hunk: `git apply --check --unidiff-zero -R` on the root succeeds → kept (left out); `git apply --check --unidiff-zero` succeeds → pending; else conflict. `keep` = `git apply --unidiff-zero` in the root; `drop` = `git apply --unidiff-zero -R` in the worktree. A binary file is one hunk-less change; keep copies the file, drop restores the base blob (`git show <base>:<path>`, or removes a new file).

- [ ] **Step 1: Write failing tests**: `test_parse_hunks_of_a_zero_context_diff` (two hunks, a pure insertion with old_count 0, a pure deletion with new_count 0), `test_changes_lists_pending_hunks`, `test_uncommitted_and_untracked_agent_files_count`, `test_keep_applies_one_hunk_only`, `test_kept_hunk_leaves_the_list`, `test_keep_refuses_a_conflict` (user edits the same lines; keep returns `(False, "you changed these lines too")` and the user's file is unchanged), `test_drop_removes_the_hunk_from_the_worktree`, `test_dropped_hunk_stays_out_after_merge` (drop then `worktree.merge`: the dropped text is not in the root), `test_no_newline_at_end_round_trips`, `test_keep_all_skips_conflicts`, `test_new_and_deleted_files`.
- [ ] **Step 2: Run** `pytest tests/agents/test_review.py -q` — Expected: FAIL (no module).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same — Expected: PASS.
- [ ] **Step 5: Commit** `feat(agents): changes of a worktree session, keep and drop one hunk`.

### Task 6: What the review tab shows (pure)

**Files:**
- Create: `src/candide/ui/review_view.py`
- Test: `tests/ui/test_review_view.py`

**Interfaces:**
- Consumes: Task 5 `FileChanges`, `Hunk`.
- Produces:
  ```python
  def phantoms(changes: FileChanges, block_count: int) -> list[tuple[int, str, list[str], int]]
      # per hunk i: a ("header", ["Keep","Drop"] or ["conflict","Drop"], tag=i) and, when it removed
      # lines, a ("removed", hunk.removed, tag=i), both above block new_start-1 (0-based); a hunk
      # with new_count 0 anchors above block new_start (after it), capped at block_count
  def line_changes(changes: FileChanges) -> list[tuple[int, int, str]]   # (first, count, "added"|"modified")
  def hunk_at(changes: FileChanges, block: int) -> int | None            # the hunk under or just below a caret block
  def list_rows(files: list[FileChanges]) -> list[tuple[str, int]]       # (path, pending count) for the panel
  ```

- [ ] **Step 1: Write failing tests**: `test_modified_hunk_gives_header_and_removed_rows`, `test_pure_insertion_gives_header_only`, `test_deletion_at_end_anchors_after_last_block`, `test_conflict_header_words`, `test_hunk_at_finds_the_change_under_the_caret`, `test_line_changes_mark_added_and_modified`.
- [ ] **Step 2: Run** `pytest tests/ui/test_review_view.py -q` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat(ui): review tab contents from a file's changes`.

### Task 7: The review list and tab in the window

**Files:**
- Create: `src/candide/ui/review_window.py` (`ReviewSide`, held by the window like `self._git`; prism.Model takes no mixin)
- Modify: `src/candide/ui/agents_window.py` (`_SESSION_CALLS` ~40: add "Review"; the more-menu ~541; a review section built in `build_panel`), `src/candide/app.py` (`_build_document` ~2160: a `review:` key builds an editable `vb.code_editor` on the worktree file's document)
- Test: `tests/test_app_review.py` (pattern of `tests/test_app_agents.py`; a real worktree from `worktree.create`)

**Interfaces:**
- Consumes: Tasks 4-6; `Running.worktree`; `window._modified`; `core.post`.
- Produces: `ReviewSide.start(session_id: int)`, `ReviewSide.keep(path: str, index: int)`, `ReviewSide.drop(path, index)`, `ReviewSide.keep_all()`, `ReviewSide.refresh()`. Git work runs on the window's worker, results applied with `core.post`. The tab's document is the worktree file's (`<wt.path>/<path>`); saving it (Ctrl+S, as any file) refreshes. A deleted file opens as an empty, read-only document whose lines are all removed phantoms; a binary file is listed with Keep/Drop row actions and opens no tab. After each action the file's phantoms, tinted line changes and the list are recomputed. A file with no pending change leaves the list and the next file opens; an empty list shows "All reviewed" and a Discard button (the existing discard confirmation). Keep on a path in `window._modified` sets the status "save or close <path> first" and changes nothing.

- [ ] **Step 1: Write failing tests**: `test_review_opens_the_first_changed_file`, `test_header_click_keep_applies_and_refreshes`, `test_header_click_drop`, `test_keep_refused_when_user_file_unsaved`, `test_all_reviewed_offers_discard`, `test_saving_the_review_tab_refreshes_changes`, `test_deleted_file_tab_shows_removed_lines`.
- [ ] **Step 2: Run** `pytest tests/test_app_review.py -q` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the whole Candide suite — Expected: all pass.
- [ ] **Step 5: Commit** `feat(ui): review an agent session file by file`.

### Task 8: Commands, keys, and the agent's turn

**Files:**
- Modify: `src/candide/ui/review_window.py`, `src/candide/ui/agents_window.py` (`SessionView`: `busy`, True from `submit` until `TurnEnded`/`SessionEnded`), the command registration used by other `window.*` commands, `README.md` (Agents section: a "Review" paragraph)
- Test: `tests/test_app_review.py`

**Interfaces:**
- Produces commands `review.keep`, `review.drop`, `review.next`, `review.previous`, `review.keep_all` (palette; act on the hunk at the caret via `hunk_at`), with keys that clash with no existing binding (check the debugger's JetBrains keys). While the session is busy: Drop and saving a review tab are refused with "the agent is working"; on `TurnEnded` the review refreshes. Ruling: the spec says the tab is read-only during a turn; `vb.code_editor(read_only=)` is fixed at build time, so the tab stays editable and its save is refused instead.

- [ ] **Step 1: Write failing tests**: `test_review_commands_act_on_the_change_at_the_caret`, `test_next_and_previous_move_the_caret`, `test_drop_refused_while_agent_works`, `test_turn_end_refreshes_the_review`, `test_keep_all_reports_conflicts`.
- [ ] **Step 2: Run** `pytest tests/test_app_review.py -q` — Expected: FAIL.
- [ ] **Step 3: Implement**, then the README paragraph.
- [ ] **Step 4: Run** the whole Candide suite — Expected: all pass.
- [ ] **Step 5: Commit** `feat(ui): review commands and keys; review waits for the agent's turn`.

After Task 8: screenshot a real review on Coder (the Xvfb recipe in memory `candide.md`), then ask the user before any push or prism-gui release; the release raises Candide's `prism-gui` floor.
