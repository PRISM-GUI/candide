# Review an agent's changes one by one (design)

Draft, 2026-12-20. Not yet approved.

## Why

The README promises that an agent's edits show as tracked changes you accept or reject. Today a
worktree session ends in **Merge** (everything) or **Discard** (nothing). Candide is named after
the optimist who is told all is for the best; an agent saying "done" is that optimism. The user
must be able to look at each change, keep it, drop it, or fix it, without taking the agent's word.

## Goals

- Review a **worktree session's** work change by change: Keep, Drop, or edit it first.
- Show it like tracked changes in a word processor: the agent's text in a normal editor tab,
  added and changed lines tinted, **removed lines drawn struck through between the real lines**.
- Kept changes land in the user's own files, uncommitted. The user commits them with the Changes
  panel, as any other edit.
- Merge and Discard stay, for all at once.

## Non-goals

- Folder sessions (the agent writes straight into the user's files): out, ruled by the user. There
  is no "before" to compare with.
- Live co-editing through ycpp (the CRDT). Later; this design does not depend on it.
- Sending a reason back to the agent when a change is dropped. Later.
- Word-level highlighting inside a changed line. Later.

## Anti-goals

- A kept change must never silently overwrite the user's own edits. When the user changed the same
  lines, the change is a conflict and is not applied.
- A dropped change must not come back with a later Merge.
- Nothing is applied to a file open in a tab with unsaved edits.

## Approaches (the user chose C)

- A. A list of changes in the Agents panel, read-only diff tabs, Keep/Drop per row. Cheapest, all
  pieces exist; no editing in place.
- B. Review in an editable tab of the agent's version; bars, a ✓/✗ in the margin, removed lines as
  a "3 lines removed" note with the text on hover. No PRISM work.
- **C. Real tracked changes: as B, but the removed lines are drawn in the editor, struck through,
  between the real lines.** Needs a PRISM editor feature: lines shown that are not in the text.

## What a change is

- Base: `git merge-base HEAD <agent branch>` in the user's repository.
- The agent's version of a file: its file in the worktree folder, uncommitted edits included (what
  `worktree.changed_files` already lists).
- The changes of a file: the hunks of `git diff -U0` from the base to the agent's version, so each
  change is as small as git makes it. A new file is one change; a deleted file is one change; a
  binary file is one change, listed but not opened in a tab.
- A change's state is worked out each time, from the files, never stored:
  - **kept**: the user's file already holds it (the hunk applies in reverse to the user's file);
  - **pending**: it applies to the user's file;
  - **conflict**: it applies neither way (the user changed those lines). It is shown, Keep is
    refused with "you changed these lines too", Drop still works.
  - dropped changes no longer exist: Drop removes them from the agent's version (below).

## What the user does

1. A worktree session (running or a leftover) gets a **Review** action beside Merge and Discard.
2. Review lists the changed files in the Agents panel, each with its count of pending changes, and
   opens the first file in a review tab (key `review:<session>:<path>`, title "⇄ name").
3. The review tab is an editor on the **agent's version** of the file:
   - added and modified lines have the change bar and a pale background tint;
   - the lines the agent removed or replaced are drawn just above where they were, struck through
     in the "deleted" colour, not selectable, not part of the text;
   - above each change, a small header line reads "Keep · Drop" (with "conflict" when it is one);
     clicking a word does it. Keyboard and palette commands do the same for the change at the
     caret, plus next and previous change.
4. **Keep** applies the change to the user's file (`git apply --unidiff-zero` of that one hunk).
   Refused if that file is open with unsaved edits.
5. **Drop** takes the change out of the agent's version (the hunk applied in reverse to the
   worktree file), so a later Merge cannot bring it back, and the agent sees it gone.
6. **Editing** the review tab edits the agent's file in the worktree; saving it recomputes the
   changes. So "fix, then keep" is: edit, save, Keep.
7. While the agent is in a turn, the review tab is read-only and Drop is refused ("the agent is
   working"); both come back, refreshed, when the turn ends. Keep is allowed (it reads only).
8. When a file has no pending change left, the list moves to the next one. When none are left the
   panel says "All reviewed" and offers Discard (the kept work is already in the user's files).
9. **Keep all** keeps every pending change of the session at once (conflicts are skipped and
   listed).

Calls made by me (reviewer's questions), for the user to check:

- Kept changes disappear from the review tab and the counts. No "undo keep" in this version: the
  kept change is an ordinary uncommitted edit, discarded from the Changes panel if needed.
- Merge itself is unchanged. Its existing guard already refuses when the user's files have
  uncommitted changes in the same files, so it cannot apply a kept change twice; during a review
  the message points to Keep all.
- Drop on a change the agent already committed on its branch: the reverse edit stays uncommitted
  in the worktree. Merge commits the worktree's uncommitted edits before merging (it already
  does), so a dropped change never comes back.
- A header line is drawn above every change, a pure addition included. "Keep" and "Drop" sit at
  the start of the header, so a click is found by its x range.
- A new file opens with all its lines tinted. A deleted file opens as an empty tab whose lines are
  all removed (phantom) lines. File modes are ignored; renames are a deletion plus a new file.
- Development runs against a local PRISM build (Coder's builddir); Candide's floor is raised once
  prism-gui is released.

## The PRISM piece: lines that are not in the text

On `prism::text::Document`, with a Python binding, beside line notes and line changes:

- **Phantom lines**: read-only lines drawn above a block (or after the last), each with a style:
  `removed` (struck through, deleted colour, tinted background) or `header` (small, muted, with
  clickable words). Not part of the text: the caret, selection, copy, find and line numbers skip
  them; they take height in the layout and scroll with the text. They follow edits like gutter
  marks: an edit above moves them with their block; deleting their block moves them to the next.
- A click on a header word calls back with the phantom line's tag and the word.
- Anchoring: by block, carried through edits the way gutter marks are (with the app's tag); the
  phantom lines' height is added to their block's layout, so scrolling, hit-testing and "line at
  y" account for them. Caret up/down, selection, copy, find and line numbers skip them. No
  virtual-row concept exists in the text view today.
- **Line tint**: `set_line_changes` gains a way to also tint the changed lines' background.
- Works with wrapping on and off, at 1x and 2x, in the default and classic themes; a pixel test
  shows a removed line between two real lines.

## Constraints

- Candide's git calls go through its Git wrapper (`-c core.fsmonitor=false`, no external diff).
- Worktree sessions need a trusted folder (already true).
- Pure logic (hunk parsing, states, which hunk is at a line) lives apart from the window and is
  tested without a UI, like `git_view.py`.
- Needs a prism-gui release with the PRISM piece; raise Candide's floor then.

## Left to the builder

- Names of the commands and their keys (no clash with existing bindings, the debugger's included).
- The exact colours, within the theme's existing deleted/added tones.
- How the review list looks in the Agents panel (it can reuse the Changes panel's rows).
