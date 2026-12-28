# Editing

Text, pages, search, and what changes the code for you.

## Files and keys

Files open in tabs you can move and split; each opens again where its caret was. Syntax is coloured for 280 languages (KDE's
definitions) and code folds with the triangles beside the lines. Drop files on the window to open them, or a picture to show it to the
agent. A Markdown page is shown beside its source as on GitHub, with its pictures and badges; one that cannot be shown is in Problems.
The settings above a page (`title: ...` between two `---`) are a block of code there, and the links of Obsidian and Quartz lead to the page or
picture they name: `[[Page]]`, `[[folder/Page#Heading|words]]`, `![[picture.png]]`.
So is a reStructuredText one (`.rst`), with Sphinx's directives and roles: links between the pages, tables, cards, notes, formulas, files that
are included. What Sphinx works out from the code (`autoclass`) or an extension draws is named by its line, and the project's `conf.py` is never run.
Issues, pull requests and releases show the pictures GitHub hosts.

| To do this | Keys |
| --- | --- |
| Find any command, by its words | Ctrl+Shift+P |
| Go to a file, or to a place: `app.py:42`, or a line pasted from a compiler or a traceback | Ctrl+P |
| Go to a line | Ctrl+G |
| Next error, previous error | F4, Shift+F4 |
| From a file to its tests, and back: `names.py` and `test_names.py`, `http.go` and `http_test.go`; without such a name, the tests that import it | Ctrl+Alt+Shift+T |
| New file (`folder/name.py` makes the folder) | Ctrl+N |
| Open another project (or File > Open Recent) | Ctrl+O |
| Save all | Ctrl+Alt+S |
| Open the closed tab again | Ctrl+Shift+T |
| Put a tab beside the others, and back | Ctrl+Alt+\ |
| Show or hide the last panel | Ctrl+J |
| Select more, select less | Shift+Alt+Right, Shift+Alt+Left |
| Fold, unfold | Ctrl+-, Ctrl+= |
| Format the selected lines (ruff, black, clang-format or the language server) | Ctrl+K Ctrl+F |
| Organize the imports (the settings can do it at each save) | Shift+Alt+O |
| Mark a line with a bookmark, go to the next one (Go > Bookmark > Bookmarks… lists them) | Ctrl+Alt+B, Ctrl+Alt+J |

"Edit > Lines" sorts the selected lines, joins them, and makes the selection (or the word at the caret) upper or lower case.
The status bar says how much is selected.

## Writing pages

In a Markdown file, Enter goes on with a list, a task list or a quote, and leaves it when the item is empty; Tab puts an empty item under the
one above. After `](` the list offers the files of the project (its pictures after `![`), and after `#` the headings of the page. An
address pasted on selected words makes them a link; `*`, `_`, `` ` `` and `~` typed on them go around. A picture you paste is
saved beside the page, where its other pictures are or in `images/`, and shown at the caret: type what it shows. It works in LaTeX and
reStructuredText files too, and in a text cell of a notebook, which keeps the picture itself. "Format Document" aligns the columns of the tables.

## Two files compared

Right-click a file in the Files panel, "Compare with…", or File > Compare With… for the one shown: the
difference opens in a tab, what is not saved yet included. File > Compare With Clipboard, also on a right click in the text, does it
with what you copied: against the selected lines, or the whole file when none is.

## Search

Ctrl+Shift+F searches the project's files as you type: whole words, case, regular
expressions, in the folders or file patterns you name. Ctrl+Shift+H replaces too, in one go; lines you leave
out stay as they are. Files git ignores are skipped unless you give a path to them (`./build`).

## Help from the language

Python through basedpyright (or ty, pyright, pylsp: "Choose Language Server…"),
C and C++ through clangd with the active build folder's `compile_commands.json`, Rust, Fortran and more: see
[Languages](languages.md). Hover, go to
definition and declaration, implementation (the methods that override this one, the classes made from this one: Ctrl+Alt+F12), type definition, references, symbols, rename, problems as you type, and the quick fixes and refactorings each server knows (Ctrl+.). One that creates, renames or deletes files is shown first, and Edit > Undo File Changes takes it back.
Types, functions and macros have the colour the server gives them. "View > In the Editor > Types and Argument Names" shows, within the lines, what the
code leaves out. The completions open as you type a name, after a dot (`->` and `::` in C++), and with Ctrl+Space. Beside the list is what the name picked is: its signature and its documentation, which
the wheel scrolls. A function picked from the completions brings its arguments: Tab goes from one to the next. A name that is not
imported yet is among them too, with where it comes from beside it: taking it adds the import, or the `#include`, at the top of the file. One Ctrl+Z
takes both back (in TypeScript and Rust, two). In a notebook the import goes to the cell that has the others.

"Go > Show Definition Here" (Alt+F12) opens the definition of the name at the caret in a window over the file, to read it without leaving where you
are; "Go There" goes to it. "Go > Last Edit" (Ctrl+K Ctrl+Q) goes back to where you typed last, and again to the place before.

While you scroll in a long function, its first line stays at the top of the editor, below those of its namespaces and of its class.
A click on one goes there. A brace alone on its line shows as the line that names what it opens.
"View > In the Editor > Function Headers at the Top" turns this off. With Neovim's keys it is always off.

Thin lines show the steps of the indentation in code; "View > In the Editor > Indentation Lines" turns them off. "View > In the Editor > Spaces and Tabs" shows each space as
a dot and each tab as an arrow, and underlines in red the no-break spaces that come with code pasted from a web page. "Go > Go to Matching Bracket"
(Ctrl+Shift+\) goes from a bracket to the other of the pair, or to the one open around the caret; "Edit > Selection > Select to Matching Bracket" selects
all that is between.

## Extract a variable or a function

Select an expression, then "Edit > Refactor > Extract Variable" (Ctrl+Alt+V): it gets a name, on a line of its own above. Select statements, then "Edit >
Refactor > Extract Function" (Ctrl+Alt+M): they become a function above the one they were in, or a method of the same class when they use `self`. It takes what
they read, and gives back what is read after them. The new name is selected in both places: type a better one. When it cannot be done without
changing what the program does, the status bar says why.

"Edit > Refactor > Inline Variable" (Ctrl+Alt+I) is the way back: with the caret on a variable, its value is written wherever it is read, and its line goes. The status
bar says so when that value is now computed later, or more than once. The three are in Quick Fix too.

Candide does this itself for Python. For the other languages it asks the language server: clangd, rust-analyzer, gopls and TypeScript's know how.

## Renaming files

Rename or move a file from the Files panel: its tab (with what can be undone), its breakpoints, its open diff and what names it follow: Python's
imports, the code below them and modules named in strings, CI files and Markdown pages, `#include` lines, JavaScript's and TypeScript's imports (by an alias of `tsconfig.json` or `package.json` too),
the sources in Meson's and CMake's files, also those put together from a variable. What only you can tell is
said. A Rust file or folder takes its
`mod` and `use` lines along, by rust-analyzer. A Python, C, C++, JavaScript or TypeScript file renamed in a terminal or by an agent is noticed, and one line offers the same.

## Snippets

"Edit > Document the Function" (Ctrl+K Ctrl+D, and in the list of Ctrl+.) writes the documentation of the function or the class at the caret, to fill in: Tab
goes from one place to the next. In Python it has the parameters with their types, what is returned, yielded and raised, in the way of the
file or of its folder: numpy's, Google's or Sphinx's (numpy's when nothing says). In C, C++, JavaScript and TypeScript it is a comment above, with
`@param` or `\param`, `/** */` or `///` as the file does; in Rust and Go, a comment to write in.

What you write often comes back under a short name. Select it, then "Edit > Insert Snippet…" and "New Snippet from the Selection…": give it a
name, and the language it is for. From then on the name is in the completions while you type it, and in that list. `${1:name}` is a place
to fill in: Tab goes from one to the next, and the same number is filled in everywhere at once. `$0` is where the caret ends. The lines take the
indentation of the place where it goes. A right click in the list changes or removes one. They are yours, for every project, and work in the
cells of a notebook too.

## Misspelt words

"View > In the Editor > Misspelt Words" underlines the mistakes one makes when typing, in the code as in the text. "Quick Fix" (Ctrl+.) on such a word
corrects it, or keeps it as right in this project. "Go > Misspelt Words of the Project" lists those of all its files in the Search panel. They
are found by [typos](https://github.com/crate-ci/typos), which Candide offers to install for itself the first time: it knows the usual mistakes
of English rather than every word there is, so names and other languages are left alone. A `typos.toml` in the project is followed.

## What a file was before

Candide keeps a version at each save, and each time an agent, a tool or git changes a file, with who
wrote it when it is known. "History of this file" shows them among its commits: open the change since one, or take it back in the
editor. File, Deleted Files… brings deleted ones back. Kept on this computer only, outside the project, for 30 days (50 versions a file,
50 MB a project); nothing for files git ignores, binary ones or those over 1 MB.
