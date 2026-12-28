# Data, notebooks and the console



## Pictures and data files

A picture opens as one, with its size. A CSV, TSV, JSON lines or Parquet file opens as a table: type
`speed > 400 order by time` to see only those rows (it is SQL's WHERE), and choose the columns to plot. Millions of rows are read
in the background. "Open as text" is there too. A SQLite or DuckDB database and an Excel file open the same way, with a choice of the table or of the
sheet; nothing is written to them. A CDF, HDF5, NetCDF or FITS file shows its variables, with what they are and their
units; the one you select is drawn against its time, as curves or as a spectrogram, and Ctrl+click draws several: together when
they have the same unit, else one below the other over the same time. A variable with more axes (a particle distribution) has a
choice of the two that are drawn, and of where the others are cut. "About the file" unfolds what the file says of itself. This
needs `pycdfpp` (CDF), `h5py` (HDF5, NetCDF 4) or `numpy` (NetCDF 3, FITS; `astropy` for its compressed images) in the project's Python: the page offers to install it.

## PDF files

A PDF opens in a tab. The wheel goes through the pages, Ctrl+wheel zooms, "Chapters…" goes to one, and the field at the top finds words.
Drag over the text to select it, Ctrl+C copies it, as the right-click menu does, for a whole page too. Links are followed, those of the web in the browser. A PDF written again is read again, at the same place. An agent can read its text.
One with a password asks for it; it is kept while the tab is open, and nowhere else.

A [LaTeX paper](languages.md#latex) has its PDF beside its text.

## Jupyter notebooks

An `.ipynb` file opens as a page: its text, code, tables, pictures and errors, each cell edited
in its place. Shift+Enter runs a cell and goes to the next one, Ctrl+Enter only runs it, the arrows go from cell to
cell, Enter or a double click edits a text, Ctrl+F finds in all of them; the chosen cell has a bar on its left, and in its corner small buttons to run, move, add and delete; the rest is in the Cells menu and on a right click. Cells run in the project's own Python, which needs `ipykernel`: Candide offers to install it.
F12, Shift+F12 and F2 (definition, uses, rename) work in a cell, for all cells and the project's files; a name renamed in a file is renamed in the notebooks that use it.
Formulas are drawn, there and wherever Mermaid is: `$ ... $` in a sentence, `$$ ... $$` alone, GitHub's ``$` ... `$`` and `math` blocks; sympy's results as well.
In what others wrote on GitHub, a formula or a diagram that does not show all its words (`\phantom`, white letters, a link's description) stays as it is written: an agent reads that text too.
"Cells > Kernel" lists the other Jupyter kernels of the machine (R, Julia...). When a cell asks something (`input()`), a line under it takes the answer.
Nothing runs, and nothing is loaded from the web, when a notebook opens. A saved file only changes where you changed it.
Agents can read cells, and change and run them once you agree (`notebook.*`). In an error, "Cell In[3], line 2" and the files it names lead there.

### Running a script part by part

A line `# %%` in a Python file begins a cell, as in Spyder and VS Code; what follows it on the line is its name (`# %% Plot`).
"Run Cell", "Run Above" and "Debug Cell" are written over each. Ctrl+Enter runs the cell of the caret, Ctrl+Shift+Enter goes on to the next one; the Cells menu has the rest.
The results show beside the script, one under another in its order: text, tables, plots, errors. A figure of Plotly is drawn too,
without a browser (not its 3D ones nor its maps: a line then says what to run to see it as a picture). They stay with their cell while you edit,
and say "changed since" when its code is no longer what ran. A click on a name goes to the cell, and an error has the line numbers of the script.
A text cell (`# %% [markdown]`, its lines written as comments) reads as a page among them. What a cell leaves in memory is there for the next ones, until "Restart Kernel". The edited files are saved before a cell runs.
The results are back when the script is opened again, on this computer only and outside the project; "Clear All Results" forgets them.

The line under the results tries something with what is in memory, without writing it in the script: Enter runs it, Shift+Enter goes to a new line, Up and
Down bring back the ones before, and so does a click on one's name.

Once a cell has run, the completions also have what its kernel knows: the columns of a data frame (`table.pri`, `table["pri`), the keys of a dictionary, the
names a cell made. It is so in a notebook, in a script with cells and in the line under its results, and for the kernels of other languages. A kernel that is
running a cell is not asked. The **Variables** panel, at the bottom once a cell of a script or of a notebook has run, lists what is in memory: type, size, value. A
double click opens an array, a data frame or a list as a table with its plot, which follows the cells that run.

"Debug Cell" runs one cell under the debugger, with all that the cells before it left in memory. It stops at the breakpoints of the cell, or at its first
line when it has none, and also in a function that another cell made. Debug > Stop ends the cell; the kernel and its memory stay. A cell that begins with
`%%` cannot be debugged. It needs `debugpy` in the project's Python.
Cells > "Profile Cell" runs one and shows where its time went, in the Profile tab.

Cells > "Save as a Notebook" writes the script beside itself as a `.ipynb`, with the results of the cells that did not change since. In a notebook,
"Save as a Python Script" does the opposite. Neither ever writes over a file.

Without any `# %%`, select lines and press Alt+Shift+E ("Run Selected Lines", also on a right click); with nothing selected, the line of the caret runs.
It uses the project's own Python with `ipykernel`, as notebooks do, in the script's folder.

## A Python console

The Console panel, at the bottom, runs lines of Python in the project's own environment: `import` finds its packages and the files of the folder.
Enter runs the line, Shift+Enter goes to a new one, Up and Down bring back the ones before. Results show as in a notebook, with their tables, plots and errors,
and the Variables panel lists what is in memory. The buttons beside the line interrupt what runs, restart Python and clear the results.
It needs `ipykernel` in that environment: Candide offers to install it.

A second console, in Candide's own Python, is for scripts that drive Candide itself: View > Panels > Candide Console. There, `run("trends.plot", sql="...")`
runs a command, as an agent does.

## Web requests

A `.http` or `.rest` file, as JetBrains' HTTP Client and VS Code's REST Client write them, is read as requests: there is a Send above each
one, and the answer shows beside the code. `@name = value` lines hold what the whole file uses, `{{name}}` puts it in a request, and a line
beginning with `###` begins another one, the words after it naming it. Run > Send Request sends the request the caret is in.

```http
@host = http://127.0.0.1:8000

### List the missions
GET {{host}}/missions?limit=3
Accept: application/json

### Add one
POST {{host}}/missions
Content-Type: application/json

{"name": "{{$uuid}}"}
```

`http-client.env.json`, in the folder of the file or the nearest above it in the project, names environments: `{"dev": {"host": "http://127.0.0.1:8000"}}`.
The words above a request then read "With: dev", and a click on them lists the environments. `http-client.private.env.json` wins over it, name by name.
The answer reads as JSON with its indentation, or as what it is when it is a picture; Headers and What was sent stand beside it, with what proves
who asked hidden. A value nobody gives stops the request, and its name is said. A JetBrains script beside a request is not run.

A redirect to another server gets none of what may prove who asks, and no body: the answer is then the redirect itself.

An agent sends one with `http.send`, and you are asked each time: the question says where it goes, what goes along, and which private values it uses.
