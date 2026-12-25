# Settings, keys and notifications

## Settings and keys

"File > Settings…" (Ctrl+,) sets the theme, the font of code, the shell of the terminals, the language server and the formatter of each language, format on save and the
keys. It says what is not installed, and installs what you pick (ruff, black, clang-format) into Candide's tools environment. Keys start from Candide's
own, VS Code's or JetBrains'; the table lists every action, and you type a new key in its Key cell.
A key given to one action is taken from the other that had it. Commands without a menu can have a key
too: they then show in a "My Keys" menu.

The settings are one file, `settings.toml`, in Candide's settings folder (`~/.config/candide` on
Linux). A project can turn format on save on for itself in `.candide/settings.toml`; it cannot
change your keys, your font or your theme.

```toml
theme = "light"
font = "Fira Code"        # of code, one this machine has; Candide's own without it
keymap = "vscode"
format_on_save = true
wrap = "prose"            # long lines go on in the next row: in "prose" (text and Markdown), "always" or "never"
servers = { python = "ty" }
formatters = { python = "black", cpp = "nothing" }  # by default the first one found, or the language server
close_pairs = false       # a bracket or a quote typed brings the one that closes it
neovim = true             # your own Neovim edits the text

[keys]
"window.go_to_file" = "Ctrl+Shift+J"
"meson.build" = ""           # no key
```

## Neovim keys

Your hands know Vim? "Neovim keys" in the settings, or in the palette, lets your own Neovim (0.10 or newer) edit the text of the
editors: every motion, macro, register, `.`, mapping and text plugin is the real one. The status bar shows the mode, the command
line and the messages.

- `:w`, `:q`, `:e file` and `gf` save, close and open in Candide; `:e` of a new name makes the file, `:w other-name` writes a copy
  in the project. Language servers, agents and formatters go on as before: what
  they change reaches Neovim, and the other way round. Ctrl+Space, and typing, open Candide's completions.
- What a search found is lit, `:s` shows what it would do while you type it, and Ctrl+N's words show above the caret.
- Undo, with `u`, Ctrl+Z or the Edit menu, is Neovim's. Several carets (Alt+click) type together until Esc.
- Neovim has the plain keys and Ctrl with a letter, except Ctrl+S, Ctrl+P and Ctrl+Q and the keys you gave to actions
  yourself. The others stay Candide's (Ctrl+Shift+P, F12…). Ctrl+V is Vim's in normal mode and pastes in insert mode.
- Your configuration is loaded in folders you trust. `vim.g.candide` is set before it, to leave out what Candide does already:

```lua
if not vim.g.candide then
  -- language servers, completion, a file tree, a status line
end
```

## Dots and notifications

A dot on a panel's icon or tab says that something there is new: an agent answered or asks, a build or
the tests failed, a file that is not open has new errors, GitHub has a new issue, pull request, failed
CI run or commit. Showing the panel clears it. GitHub is looked at every five minutes, every minute
while a CI run goes on.

While you are in another program, the desktop tells you when an agent asks or is done, when a build,
the tests or a program of more than ten seconds ends, and what is new on GitHub. A click brings Candide forward
and opens the panel; macOS asks once whether Candide may notify you. On Windows an icon beside the clock says it, and stays up to ten
minutes for your click (not tried on a real Windows yet); when Windows does not take it, the window's icon blinks. "File > Settings…" turns each kind off.
