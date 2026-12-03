# Git panel and right-click menus

## Why

The user, 2026-12-03: the git/GitHub UI "looks like someone threw widgets/buttons randomly on the
screen", and Candide "misses many right click menus in many places". Approved layout: the one
VS Code and JetBrains use for source control.

## What

**Changes panel**

```
 main  ↑2 ↓1                     ⟳  ⇣  ⇡  ⋯     branch line; toolbar: fetch, pull, push, more
 [ Commit message                          ]
 [          Commit (3 staged)              ]     the only filled button
 Filter
 ▾ Staged (3)                         − ⟲        header actions on hover
     app.py         M
 ▾ Changes (2)                        + ⟲
 ▾ Incoming (1)
 ▾ Pull requests (4)                  +
```

- No Stage / Unstage / Stage all / Check out / Pull request buttons: rows act on double-click
  (open the diff), on right-click (a menu) and through small actions shown on the hovered row.
- The pull request form is a dialog with its labels in a column and Create / Cancel at the bottom
  right.

**Right-click menus**

| Where | Items |
|---|---|
| changed file | Open diff, Open file, Stage / Unstage, Discard changes (asks), Copy path, Show in Files |
| pull request | Check out, Open in browser, Copy link |
| Files tree | New file, New folder, Rename, Delete (asks), Copy path, Copy relative path, Open diff, Stage |
| editor | Go to definition, Find references, Rename symbol, Quick fix, Format document, Cut, Copy, Paste |
| editor tab | Close, Close others, Close saved, Copy path, Show in Files |
| Problems / Build / Console | Copy, Copy all, Clear |

## PRISM pieces (built first, each tested and in the widget gallery)

1. A right press on a tree, list or table row selects that row before the container's context
   menu opens (every desktop toolkit does), so the menu acts on the row under the pointer.
2. A context menu's items can be replaced, and set just before it opens: Python
   `handle.items = [...]` and `handle.on_open(cb)`, `cb()` returning the items to show (or None
   to keep them). C++: the same through the field.
3. Row actions: a tree source may give a row small actions (a glyph each), drawn at the row's
   right while the pointer is over it; a click runs the action, without selecting the row.
4. A form: labels in a column of their own width, fields beside them (`vb.form`).
5. A tab bar's right-click menu (dock tabs): Close, Close others, and the app's own items.

## Approaches

- Menus whose items follow the selection (chosen): one menu per container, its items set when it
  opens from the row the right press selected. One code path for every list.
- One menu per row: a menu field per row, rebuilt with the rows. Rejected: many fields, and rows
  of a virtual list are not all built.
- Right-click opening the menu without selecting (today): the menu cannot know its row.

## Order

1. PRISM 1-2, then Candide menus on the Changes rows and the Files tree.
2. PRISM 3-4, then the Changes panel layout and the pull request dialog.
3. PRISM 5, then the remaining menus (editor, tabs, Problems / Build / Console).
