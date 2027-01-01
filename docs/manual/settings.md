# Settings, keys and notifications

![The Keys page of the settings: each action with its key, and a list to begin from the keys of another editor](../pictures/settings.png)

To change a key:

1. Press Ctrl+, (File > Settings…) and open the "Keys" page.
2. Type a part of the action's name in the filter.
3. Double-click its Key cell, type the new key, for example `Ctrl+Shift+J`, and press Enter.

## Settings and keys

![The light theme: the same editor and panels on a light background](../pictures/settings-light.png)

"File > Settings…" (Ctrl+,) sets the theme, dark or light, the font of code, the shell of the terminals, the language server and the formatter of each language, format on save and the
keys. It says what is not installed, and installs what you pick (ruff, black, clang-format) into Candide's tools environment. Keys start from Candide's
own, VS Code's or JetBrains'; the table lists every action, and you type a new key in its Key cell.
A key given to one action is taken from the other that had it. Commands without a menu can have a key
too: they then show in a "My Keys" menu.

The settings are one file, `settings.toml`, in Candide's settings folder (`~/.config/candide` on
Linux). A project can turn format on save on for itself in `.candide/settings.toml`, and say which of its
[build files count as code](languages.md#build-files); it cannot change your keys, your font or your theme. Git ignores that folder:
`git add -f .candide/settings.toml` shares the file with the project.

```toml
theme = "light"
font = "Fira Code"        # of code, one this machine has; Candide's own without it
keymap = "vscode"
format_on_save = true
wrap = "prose"            # long lines go on in the next row: in "prose" (text and Markdown), "always" or "never"
servers = { python = "ty" }
formatters = { python = "black", cpp = "nothing" }  # by default the first one found, or the language server
indent_guides = false     # thin lines at each step of the indentation, in code
spaces_shown = true       # a dot for each space, an arrow for each tab
wave_gap = 12             # pixels between a wave of a simulation and the next, 2 to 40
suggestions = true        # what the server below would write next, greyed at the caret
close_pairs = false       # a bracket or a quote typed brings the one that closes it
neovim = true             # your own Neovim edits the text

[keys]
"window.go_to_file" = "Ctrl+Shift+J"
"meson.build" = ""           # no key
```

## Text suggested as you type

A model can propose what comes next: the end of the line, or the lines of a function. It shows greyed at the caret when you stop typing for a moment.
Tab writes it, Ctrl+Right (Option+Right on a Mac) its next word, Escape drops it, and you can type on without looking at it.

Candide brings no model and calls no service: you name a server. One on your machine is easiest, for example

```sh
llama-server -hf ggml-org/Qwen2.5-Coder-1.5B-Q8_0-GGUF --port 8080    # llama.cpp
ollama pull qwen2.5-coder:1.5b-base                                    # or Ollama
```

Then in "File > Settings… > Suggestions" type its address, `http://localhost:8080/v1` (Ollama: `http://localhost:11434/v1`, and the model's name), press
"Save and Try", which says how long it takes to answer, and check the box above. "View > In the Editor > Text Suggested as You Type" turns it off and on. A lab's server
does as well (vLLM, llama.cpp): give the name of the environment variable that holds your key, and the file of its certificate when the system does not know it.

The model must be one that fills in the middle of a text, as those made for code do (Qwen Coder, StarCoder, Codestral, DeepSeek Coder); one made to chat answers beside the
point. About 8,000 letters before the caret and 2,000 after are sent, to that server only. In a notebook, and in the line under a script's
results, the code above goes with it. Nothing is sent of files that git ignores, of those that hold passwords or keys by their name or their folder (`.env`, `*.pem`,
`secrets/`, a name with "secret" or "credential"…), in a git repository that you did not trust, nor while [Neovim](#neovim-keys) edits the text. A project's settings cannot name a server, nor turn this on.

```toml
suggestions = true

[suggestion_server]
url = "https://models.my-lab.example/v1"
model = "qwen3-coder"
key_variable = "LAB_KEY"
certificate = "~/lab-ca.pem"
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

A small ring turns in the dot's place while something goes on there: a build, the tests, a program that
runs, a git command, GitHub being read or written to, a search, a package being installed, or an agent at work. It gives way to the dot when
an agent asks you something.

While you are in another program, the desktop tells you when an agent asks or is done, when a build,
the tests or a program of more than ten seconds ends, and what is new on GitHub. A click brings Candide forward
and opens the panel; macOS asks once whether Candide may notify you. On Windows an icon beside the clock says it, and stays up to ten
minutes for your click (not tried on a real Windows yet); when Windows does not take it, the window's icon blinks. "File > Settings…" turns each kind off.
