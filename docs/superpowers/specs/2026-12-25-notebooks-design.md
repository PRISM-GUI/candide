# Notebooks

A scientist opens `analysis.ipynb` in a tab, reads it, edits cells, runs them with the project's own Python, sees what
each prints and draws, and saves a file that Jupyter and git still like.

## The file (`core/notebook.py`)

Plain JSON, nbformat 4. The notebook is the dict that was read: fields Candide does not know stay where they are. The way
it was written (indent, `\u` escapes, line ends, last newline) is looked at once and used again, so opening and saving
gives the same bytes. Only an edited cell's `source` is written anew, in lines as Jupyter does. New cells get an id when
the format has them (4.5). A file that is not such JSON (a merge conflict, nbformat 3) opens as text, and the status bar
says why. Reading and writing happen on a worker; 50 MB at most.

## The kernel

    Candide  --JSON lines-->  helper (project's python -I)  --jupyter_client-->  ipykernel

- `notebook_helper/candide_kernel.py` runs in the project's Python and uses the `jupyter_client` that comes with
  `ipykernel`. It takes `run`, `interrupt` and `stop`; it says `ready`, `missing`, `count`, `output`, `clear`, `done`,
  `died` and `failed`. The end of its input ends the kernel. Restarting is a new helper.
- It only starts the ipykernel of that same Python: a kernelspec in the user's or the project's folders could name any
  program.
- `core/notebook_kernel.py` starts it in a process group and reads it on a thread. What it says is untrusted: a line, a cell's text
  and a cell's pictures have a limit, and what is over is dropped and said.
- One cell runs at a time; the others wait in Candide. An error, an interrupt or the kernel's end empties the line.
- The kernel stays while the project's window is open, also with the tab closed, as in Jupyter.

## The tab (`ui/notebook_page.py`, `ui/notebook_window.py`)

PRISM's Python package has no scroll area, no editor that grows with its text and no list of parts, so cells cannot each be
a widget. Instead:

- Above, the whole notebook as one page, in one scrolling column: each cell with its number, its code in colour or its
  Markdown rendered, and under it what it printed: text, tables, pictures, errors.
- Below, the code editor of the chosen cell. A click in the page chooses. The page follows what is typed.

The page is one Markdown document. A cell's header is a link whose address holds a secret made for this tab, so that a
notebook cannot forge one. A Markdown cell that swallows the next header (a code fence left open) is shown as its source.

A Notebook menu, there only with a notebook in front, has the actions and their keys. The same on a right click.
Ctrl+Enter runs. Jupyter's Shift+Enter cannot come to a menu while an editor of PRISM has the keyboard, so
Ctrl+Shift+Enter runs and goes on.

## Security

Opening runs nothing and loads nothing from the network. HTML and JavaScript are never executed: of `text/html` only a
table's words are read, else the plain text shows. Pictures go through the code Markdown pages use (their pixels are
counted before they are decoded, SVG is drawn in a program of its own, without references). Running needs a trusted
folder and an action of the user, or their approval when an agent asks.

## Agents

`notebook.cells` (sources and results as text, a picture is only named), `notebook.edit` and `notebook.run`; the last two ask
the user. They work on the open notebook, and open it when it is not.

## Not now

Another kernel than Python's, widgets, `input()`, completion from the kernel, outputs that change in place.
