# Neovim keys

For people whose hands know Vim: while "Neovim keys" is on, the user's own Neovim edits the text of Candide's
editors, so every motion, macro, register, mapping and plugin that works on text is the real one.

## Who does what

- Neovim runs as a child of the window (`nvim --embed --headless`, msgpack RPC on its pipes). It has the keys, the modes, the
  registers and its undo tree. It draws nothing.
- Candide's document stays the truth for the rest: saving, language servers, agents, the tabs.
- A small Lua file (`neovim/candide.lua`), sent once at the start, is the only thing that runs inside Neovim. It reports; it
  decides nothing about files.

| Part | What it does |
|---|---|
| `neovim/msgpack.py` | the subset Neovim speaks, bounded in depth and size |
| `neovim/client.py` | the child process: calls, notifications, the end |
| `neovim/mirror.py` | pure: what a Neovim buffer holds, and the change that brings one side to the other |
| `neovim/keys.py` | pure: PRISM's name of a key as Neovim's, and which keys stay Candide's |
| `neovim/candide.lua` | inside Neovim: buffers, cursor, modes, `:w`, `:q`, `:e` |
| `ui/neovim_window.py` | `NeovimSide`, held by the window: joins them |
| `ui/editor_keys.py` | the seam: the three PRISM calls the mode needs |

## Two texts, one truth

Each file shown gets a Neovim buffer (`buftype=acwrite`: it never writes the disk), watched with `nvim_buf_attach`.
Neovim puts the changes in order, the document wins:

1. Neovim numbers its changes to a buffer and reports each (first line, last line, new lines). Candide keeps a mirror of the
   buffer from these reports alone, and makes the same change to the document, as one undo step.
2. A change of the document that did not come from Neovim (agent, formatter, completion, reload) is sent as one edit, with the
   number of the last change Candide has seen. Neovim refuses it when it has made another since; Candide then compares again.
3. One edit is on its way at a time. When it is settled, the document and the mirror are compared, and what differs is sent. So
   the two always meet, and a change is never sent back to where it came from.
4. A key typed while an edit is on its way: when the two touch different lines both are kept; on the same lines the document wins.
5. With each report comes the number of lines, and with each `:w` a checksum. If the mirror is wrong, Neovim's buffer is
   set again from the document.

The last line break of a file is not a line for Neovim, as when it reads a file itself.

The caret goes the same way: Neovim's is shown; one the user placed with the mouse is sent with a number, and what Neovim
reported before it saw that number is ignored.

## Commands

`:w` (and `:wa`, `:x`, `ZZ`) saves through Candide. `:q` closes the tab. `:e file`, `gf`, a tag open the file in
Candide. To know of `:q` without ending, Neovim keeps a second window of one line. Its other windows (help, splits) are closed, with a
word in the status bar. The command line and messages come from `nvim_ui_attach` (`ext_cmdline`, `ext_messages`) and show in the
status bar.

## Safety

- Off until the user turns it on; a project cannot.
- `nvim` is never taken from the project. It starts in Candide's settings folder, then changes to the project: `exrc` finds
  nothing there. No modelines, no shada, no swap files. In a folder that is not trusted: `--clean`, no user configuration.
- It ends with the window, with what it started.
- `g:candide` is set before the configuration loads, to leave out what makes no sense here (language servers, a file tree).

## Insert mode

It is Neovim's too: else `.`, abbreviations, `jk` mappings and counts would not work. Candide's completion list opens
over it; what is picked is a change of the document like any other.

## Keys

Neovim is given keys with `nvim_input`, which overtakes the calls sent before it. So a key waits for the answer of what was sent
before it (a click, a paste, an edit), 0.15 s at most: a Neovim that waits for a key (`f`, `r`) answers nothing before it has one.

What the editor shows and Neovim's window have the same height and first line, so that H, L, Ctrl+D and `zz` mean the same.

## Needed from PRISM

`Document.set_key_handler`, `set_caret_shape`, `complete`, `set_selections`, `visible_lines` and `scroll_to_line` (see
`ui/editor_keys.py`). Without the first the setting says that Candide needs a newer prism-gui.
