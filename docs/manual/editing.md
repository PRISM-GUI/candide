# Editing

Write code with the help of the language, find what you look for, and let Candide make the changes that are all alike.

![A list of completions under the caret in a C++ file: the fields of a garden bed, with their types, and what the chosen one is](../pictures/editing-completion.png)

The first five minutes:

1. Press Ctrl+P, type a part of a file's name, and press Enter.
2. Type. The completions open by themselves; Enter or Tab takes one.
3. Press F12 on a name to go where it is defined, and F4 to go to the next error.
4. Press Ctrl+Shift+P when you do not know a key: every command is there, by its words.
5. Press Ctrl+S to save.

## Files and keys

Open a file by typing a part of its name.

![Go to File: "bed" typed in the field finds three files](../pictures/editing-go-to-file.png)

1. Press Ctrl+P and type a few letters of the name.
2. Choose with Up and Down, then press Enter. With `:42` after the name, it opens at that line.

You can also drop a file on the window, or double-click it in the Files panel. Files open in tabs you can move and split, and each opens again where its
caret was. Drop a picture on the window to show it to the agent. Syntax is coloured for 280 languages (KDE's definitions), and
code folds with the triangles beside the lines.

### Markdown pages

Write a page and see what it becomes.

![A Markdown file on the left, and on the right its page: a title, a diagram and a table](../pictures/editing-page.png)

A Markdown page is shown beside its source, as on GitHub, with its pictures and badges; one that cannot be shown is in Problems.
The settings above a page (`title: ...` between two `---`) are a block of code there. Issues, pull requests and releases show the
pictures GitHub hosts.

The links of Obsidian and Quartz lead to the page or picture they name: `[[Page]]`, `[[folder/Page#Heading|words]]`,
`![[picture.png]]`. A link as the web site has it (`/guides/First-steps`, `setup.html`) opens the page it is made of. Animated PNG
pictures play in Markdown pages and picture tabs, as GIFs do.

### reStructuredText pages

A reStructuredText page (`.rst`) is shown beside its source too, with Sphinx's directives and roles: links between the pages,
tables, cards, notes, formulas, files that are included. What Sphinx works out from the code (`autoclass`) or an extension draws is
named by its line, and the project's `conf.py` is never run.

### Keys

| To do this | Keys |
| --- | --- |
| Find any command, by its words | Ctrl+Shift+P |
| Go to a file, or to a place: `app.py:42`, or a line pasted from a compiler or a traceback | Ctrl+P |
| Go to a line | Ctrl+G |
| Next error, previous error | F4, Shift+F4 |
| From a file to its tests and back: `names.py`/`test_names.py`, `http.go`/`http_test.go`; without such a name, the tests that import it | Ctrl+Alt+Shift+T |
| New file (`folder/name.py` makes the folder) | Ctrl+N |
| Open another project (or File > Open Recent) | Ctrl+O |
| Save all | Ctrl+Alt+S |
| Open the closed tab again | Ctrl+Shift+T |
| Put a tab beside the others, and back | Ctrl+Alt+\ |
| Show or hide the last panel | Ctrl+J |
| Go to the first agent's tab, the second's… | Ctrl+1 to Ctrl+9 |
| Select more, select less | Shift+Alt+Right, Shift+Alt+Left |
| Fold, unfold | Ctrl+-, Ctrl+= |
| Format the selected lines (ruff, black, clang-format or the language server) | Ctrl+K Ctrl+F |
| Organize the imports (the settings can do it at each save) | Shift+Alt+O |
| Mark a line with a bookmark, go to the next one (Go > Bookmark > Bookmarks… lists them) | Ctrl+Alt+B, Ctrl+Alt+J |

### Lines

"Edit > Lines" sorts the selected lines, joins them, and makes the selection (or the word at the caret) upper or lower case. The
status bar says how much is selected.

## Several carets

Change the same word in many places at once.

![Ten carets in a C++ file, one at each place where "bed" is written](../pictures/editing-carets.png)

1. Put the caret on a word, or select some text.
2. Press Ctrl+Shift+L (Edit > Selection > Select All Matches). The status bar says how many carets there are.
3. Type: it is written at each of them. Escape goes back to one caret.

Ctrl+Alt+Up and Ctrl+Alt+Down add a caret on the line above or below, and Alt+click adds one where you click.

## Writing pages

In a Markdown file, Enter goes on with a list, a task list or a quote, and leaves it when the item is empty. Tab puts an empty item
under the one above.

### Links

After `](` the list offers the files of the project (its pictures after `![`), and after `#` the headings of the page. An address
pasted on selected words makes them a link; `*`, `_`, `` ` `` and `~` typed on them go around.

### Pictures

A picture you paste is saved beside the page, where its other pictures are or in `images/`, and shown at the caret: type what it
shows. It works in LaTeX and reStructuredText files too, and in a text cell of a notebook, which keeps the picture itself.

### Tables

"Format Document" aligns the columns of the tables.

## Two files compared

Right-click a file in the Files panel and choose "Compare with…", or use File > Compare With… for the one shown: the difference
opens in a tab, what is not saved yet included. File > Compare With Clipboard, also on a right click in the text, does it with what
you copied: against the selected lines, or the whole file when none is.

## Search

Find a word in all the files of the project, and replace it if you want.

![The Search panel: "moisture" is found 8 times in 3 files, each line under its file](../pictures/editing-search.png)

1. Press Ctrl+Shift+F and type. The lines are listed as you type, under their files.
2. Double-click a line to go there.
3. To replace, press Ctrl+Shift+H or "Replace", type the new text, and take out the lines that should stay as they are.

The buttons beside the field are for case (Aa), whole words (ab) and regular expressions (.*). The second field says where to look: folders, or file
patterns. Files git ignores are skipped unless you give a path to them (`./build`).

## Help from the language

Get help from the language as you type: press Ctrl+. for the quick fixes and refactorings the server knows, and hover over a name to
read what it is. Python goes through basedpyright (or ty, pyright, pylsp: "Choose Language Server…"), C and C++ through clangd with
the active build folder's `compile_commands.json`, Rust, Fortran and more: see [Languages](languages.md).

### Keys

| To do this | Keys |
| --- | --- |
| Quick fixes and refactorings | Ctrl+. |
| Go to implementation: the methods that override this one, the classes made from this one | Ctrl+Alt+F12 |
| Open the completions | Ctrl+Space |
| Show the definition of the name at the caret, in a window over the file | Alt+F12 |
| Go back to where you typed last, and again to the place before | Ctrl+K Ctrl+Q |
| Go from a bracket to the other of the pair, or to the one open around the caret | Ctrl+Shift+\ |
| Go from one argument to the next, in a function picked from the completions | Tab |
| Take back a completion and the import it added (two presses in TypeScript and Rust) | Ctrl+Z |

### What the server gives

Go to definition and declaration, implementation, type definition, references, symbols, rename, and problems as you type. A quick fix
that creates, renames or deletes files is shown first, and Edit > Undo File Changes takes it back.

### Colours and types

Types, functions and macros have the colour the server gives them. "View > In the Editor > Types and Argument Names" shows, within
the lines, what the code leaves out. In a notebook, names have the colours of what they are, and "View > In the Editor > Types and
Argument Names" shows the types and argument names as in a file.

### Completions

The completions open as you type a name, after a dot (`->` and `::` in C++). Beside the list is what the name picked is: its
signature and its documentation, which the wheel scrolls. A function picked from the completions brings its arguments.

A name that is not imported yet is among them too, with where it comes from beside it: taking it adds the import, or the `#include`,
at the top of the file. In a notebook the import goes to the cell that has the others.

### Moving around

![The definition of a function, in a window over the file that calls it](../pictures/editing-peek.png)

"Go > Show Definition Here" (Alt+F12) opens the definition of the name at the caret in a window over the file, to read it without leaving
where you are; "Go There" goes to it. "Go > Last Edit" goes back to where you typed last, and again to the place before. "Go > Go to
Matching Bracket" goes from a bracket to the other of the pair, or to the one open around the caret; "Edit > Selection > Select to
Matching Bracket" selects all that is between.

### Indentation and spaces

Thin lines show the steps of the indentation in code; "View > In the Editor > Indentation Lines" turns them off. "View > In the
Editor > Spaces and Tabs" shows each space as a dot and each tab as an arrow, and underlines in red the no-break spaces that come
with code pasted from a web page.

### Function headers

While you scroll in a long function, its first line stays at the top of the editor, below those of its namespaces and of its class.
A click on one goes there. A brace alone on its line shows as the line that names what it opens.

"View > In the Editor > Function Headers at the Top" turns this off. With Neovim's keys it is always off.

## Extract a variable or a function

Select an expression, then "Edit > Refactor > Extract Variable" (Ctrl+Alt+V): it gets a name, on a line of its own above. Select
statements, then "Edit > Refactor > Extract Function" (Ctrl+Alt+M): they become a function above the one they were in, or a method
of the same class when they use `self`.

It takes what they read, and gives back what is read after them. The new name is selected in both places: type a better one. When it
cannot be done without changing what the program does, the status bar says why.

### Which language does it

Candide does this itself for Python. For the other languages it asks the language server: clangd, rust-analyzer, gopls and
TypeScript's know how.

### Inline variable

"Edit > Refactor > Inline Variable" (Ctrl+Alt+I) is the way back: with the caret on a variable, its value is written wherever it is
read, and its line goes. The three are in Quick Fix too. The status bar says so when that value is now computed later, or more than
once.

## Renaming files

Rename or move a file from the Files panel. Its tab (with what can be undone), its breakpoints and its open diff follow, and so does
what names it:

- **Python**: imports, the code below them, and modules named in strings.
- **CI files and Markdown pages**.
- **`#include` lines**.
- **JavaScript and TypeScript**: imports, by an alias of `tsconfig.json` or `package.json` too.
- **Meson and CMake**: the sources in their files, also those put together from a variable.

A Rust file or folder takes its `mod` and `use` lines along, by rust-analyzer. A Python, C, C++, JavaScript or TypeScript file
renamed in a terminal or by an agent is noticed, and one line offers the same. What only you can tell is said.

## Snippets

Document the function or class at the caret with "Edit > Document the Function" (Ctrl+K Ctrl+D, and in the list of Ctrl+.). It
writes the documentation to fill in, and Tab goes from one place to the next.

In Python it has the parameters with their types, what is returned, yielded and raised, in the way of the file or of its folder:
numpy's, Google's or Sphinx's (numpy's when nothing says). In C, C++, JavaScript and TypeScript it is a comment above, with `@param`
or `\param`, `/** */` or `///` as the file does; in Rust and Go, a comment to write in.

### Snippets of your own

What you write often comes back under a short name. Select it, then "Edit > Insert Snippet…" and "New Snippet from the Selection…":
give it a name, and the language it is for. From then on the name is in the completions while you type it, and in that list.

`${1:name}` is a place to fill in: Tab goes from one to the next, and the same number is filled in everywhere at once. `$0` is where
the caret ends. The lines take the indentation of the place where it goes.

A right click in the list changes or removes one. They are yours, for every project, and work in the cells of a notebook too.

## Misspelt words

Find misspelt words with "View > In the Editor > Misspelt Words": it underlines the mistakes you make when typing, in the code as in
the text. "Quick Fix" (Ctrl+.) on such a word corrects it, or keeps it as right in this project. "Go > Misspelt Words of the
Project" lists those of all its files in the Search panel.

They are found by [typos](https://github.com/crate-ci/typos), which Candide offers to install for itself the first time. A
`typos.toml` in the project is followed. The tool knows the usual mistakes of English rather than every word there is, so names and
other languages are left alone.

## What a file was before

See what a file was before with "History of this file": Candide keeps a version at each save, and each time an agent, a tool or git
changes a file, with who wrote it when it is known. The versions show among the file's commits: open the change since one, or take it
back in the editor. File, Deleted Files… brings deleted ones back.

These versions are kept on this computer only, outside the project, for 30 days (50 versions a file, 50 MB a project). Nothing is
kept for files git ignores, binary ones or those over 1 MB.
