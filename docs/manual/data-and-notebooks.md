# Data, notebooks and the console

## Pictures and data files

Open a picture or a data file to look inside: a picture opens as one, with its size.

### Tables

Look in a data file without writing a program.

![A CSV file open as a table: a plot of its temperature over the year, above its rows](../pictures/data-table.png)

1. Open the file from the Files panel.
2. Choose a column after "Plot", and what to draw it against.
3. To see only some rows, type a condition in the field above.

A CSV, TSV, JSON lines or Parquet file opens as a table. Type `speed > 400 order by time` to see only those rows (it is SQL's
WHERE), and choose the columns to plot; millions of rows are read in the background. "Open as text" is there too.

A SQLite or DuckDB database and an Excel file open the same way, with a choice of the table or of the sheet. Nothing is written to
them.

### Logs

See when something went wrong in a log, and how often.

![A log of five hours: the warnings and the errors over time, with a burst of errors, above the entries and the traceback of the one selected](../pictures/log-entries.png)

1. Open the log from the Files panel. Any other file: open it, then File > Open as Log.
2. Choose "Warnings and worse", or type words in the filter: `timeout|refused` is a regular expression.
3. Select an entry to read the lines under it, such as a traceback. Double-click it to go to its line.

"Kinds of messages" puts together the messages that differ only by a number, an address or an identifier, the most frequent first. Double-click one to
see its entries.

![The same log as three kinds of messages, each with its number of entries, its level and its first line](../pictures/log-kinds.png)

Candide finds the format: Python, JSON lines, logfmt, syslog, `dmesg`, containers, Kubernetes, nginx, web servers, Go, Android, Zephyr, ESP-IDF, and any
line that begins with a date. When it is wrong, choose another at the right of the filter. A log that is written to is read again, and one packed with gzip
opens too. For a format of your own, see [A log format](extending.md#a-log-format).

Agents read logs the same way, with `log.about`, `log.entries` and `log.patterns`.

### CDF, HDF5, NetCDF and FITS files

A CDF, HDF5, NetCDF or FITS file shows its variables, with what they are and their units. The one you select is drawn against its
time, as curves or as a spectrogram.

![A CDF file of the MMS mission: a spectrogram, a density and a velocity over the same time, above the list of the variables](../pictures/data.png)

Ctrl+click draws several: together when they have the same unit, else one below the other over the same time. A variable with more
axes (a particle distribution) has a choice of the two that are drawn, and of where the others are cut.

"About the file" unfolds what the file says of itself. This needs `pycdfpp` (CDF), `h5py` (HDF5, NetCDF 4) or `numpy` (NetCDF 3,
FITS; `astropy` for its compressed images) in the project's Python: the page offers to install it.

## PDF files

A PDF opens in a tab.

### Reading

The wheel goes through the pages, Ctrl+wheel zooms, "Chapters…" goes to one, and the field at the top finds words. Links are
followed, those of the web in the browser. A PDF written again is read again, at the same place.

### Selecting and copying

Drag over the text to select it; Ctrl+C copies it, as the right-click menu does, for a whole page too.

One with a password asks for it; it is kept while the tab is open, and nowhere else.

A [LaTeX paper](languages.md#latex) has its PDF beside its text.

Agents: they can read the text of the file.

## Jupyter notebooks

![A notebook: a text cell, a code cell with its result, and another with a bar plot of the rain of each season](../pictures/data-notebook.png)

Open an `.ipynb` file and press Shift+Enter: it runs a cell and goes to the next one. The
file opens as a page, its text, code, tables, pictures and errors, each cell edited in its place. A picture of Qt (a `QPixmap` or a
`QImage`, what `widget.grab()` gives) shows as a picture in the Console, in notebooks and in script cells.

### Running cells

The keys:

| To do this | Keys |
| --- | --- |
| Run the cell and go to the next one | Shift+Enter |
| Run the cell only | Ctrl+Enter |
| Go from cell to cell | The arrows |
| Edit a text cell | Enter, or a double click |
| Find in all the cells | Ctrl+F |
| Definition, uses, rename | F12, Shift+F12, F2 |

The chosen cell has a bar on its left, and small buttons in its corner to run, move, add and delete; the rest is in the Cells menu
and on a right click.

Cells run in the project's own Python, which needs `ipykernel`: Candide offers to install it. In an error, "Cell In[3], line 2" and
the files it names lead there.

### Names, rename and formulas

Definition, uses and rename work in a cell, for all cells and the project's files; a name renamed in a file is renamed in the
notebooks that use it.

Formulas are drawn, there and wherever Mermaid is: `$ ... $` in a sentence, `$$ ... $$` alone, GitHub's ``$` ... `$`` and `math`
blocks; sympy's results as well.

In what others wrote on GitHub, a formula or a diagram that does not show all its words (`\phantom`, white letters, a link's
description) stays as it is written.

### Kernels and input

"Cells > Kernel" lists the other Jupyter kernels of the machine (R, Julia...). When a cell asks something (`input()`), a line under
it takes the answer.

Nothing runs, and nothing is loaded from the web, when a notebook opens. A saved file only changes where you changed it.

### Running a script part by part

Work in a plain Python file as you would in a notebook.

![A script of two cells, and beside it what each gave: two numbers, and a plot of the temperature](../pictures/data-cells.png)

1. Write `# %%` on a line of its own, above each part.
2. Put the caret in a part and press Ctrl+Enter, or Ctrl+Shift+Enter to go on to the next one.

A line `# %%` begins a cell, as in Spyder and VS Code, and what follows it on the line
is its name (`# %% Plot`). "Run Cell", "Run Above" and "Debug Cell" are written over each cell; the Cells menu has the rest.

The keys:

| To do this | Keys |
| --- | --- |
| Run the cell of the caret | Ctrl+Enter |
| Run it and go on to the next one | Ctrl+Shift+Enter |
| Run the selected lines, or the line of the caret when none is selected | Alt+Shift+E |
| In the line under the results: run it | Enter |
| In the line under the results: go to a new line | Shift+Enter |
| In the line under the results: bring back the ones before | Up, Down |

Without any `# %%`, "Run Selected Lines" (also on a right click) runs the selected lines, or the line of the caret when none is
selected. It uses the project's own Python with `ipykernel`, as notebooks do, in the script's folder.

### Results

The results show beside the script, one under another in its order: text, tables, plots, errors. A figure of Plotly is drawn too,
without a browser (not its 3D ones nor its maps: a line then says what to run to see it as a picture).

They stay with their cell while you edit, and say "changed since" when its code is no longer what ran. A click on a name goes to the
cell, and an error has the line numbers of the script.

### The line under the results

The line under the results tries something with what is in memory, without writing it in the script. A click on the name of an
earlier one brings it back too.

### Text cells and memory

A text cell (`# %% [markdown]`, its lines written as comments) reads as a page among them. What a cell leaves in memory is there for
the next ones, until "Restart Kernel". The edited files are saved before a cell runs.

### Completions and the Variables panel

Once a cell has run, the completions also have what its kernel knows: the columns of a data frame (`table.pri`, `table["pri`), the
keys of a dictionary, the names a cell made. It is so in a notebook, in a script with cells and in the line under its results, and
for the kernels of other languages. A kernel that is running a cell is not asked.

The **Variables** panel, at the bottom once a cell of a script or of a notebook has run, lists what is in memory: type, size, value.
A double click opens an array, a data frame or a list as a table with its plot, which follows the cells that run.

### Debugging and profiling a cell

"Debug Cell" runs one cell under the debugger, with all that the cells before it left in memory. It stops at the breakpoints of the
cell, or at its first line when it has none, and also in a function that another cell made.

Debug > Stop ends the cell; the kernel and its memory stay. A cell that begins with `%%` cannot be debugged. It needs `debugpy` in
the project's Python.

Cells > "Profile Cell" runs one and shows where its time went, in the Profile tab.

### Saving as a notebook, and back

Cells > "Save as a Notebook" writes the script beside itself as a `.ipynb`, with the results of the cells that did not change since.
In a notebook, "Save as a Python Script" does the opposite. Neither ever writes over a file.

### Coming back to a script

The results are back when the script is opened again, on this computer only and outside the project; "Clear All Results" forgets
them.

Agents: they read cells, and change and run them once you agree (`notebook.*`); they read the words a formula or diagram hides on GitHub too.

## A Python console

The Console panel, at the bottom, does it: Enter runs the line,
and `import` finds its packages and the files of the folder. Shift+Enter goes to a new line, Up and Down bring back the ones before.

Results show as in a notebook, with their tables, plots and errors, and the Variables panel lists what is in memory. The buttons
beside the line interrupt what runs, restart Python and clear the results. It needs `ipykernel` in that environment: Candide offers
to install it.

### Candide's own console

A second console, in Candide's own Python, is for scripts that drive Candide itself: View > Panels > Candide Console. There,
`run("trends.plot", sql="...")` runs a command, as an agent does.

## Web requests

A `.http` or `.rest` file, as JetBrains' HTTP Client and VS Code's REST Client write
them, is read as requests: there is a Send above each one, and the answer shows beside the code. Run > Send Request sends the
request the caret is in.

### Writing the requests

`@name = value` lines hold what the whole file uses, `{{name}}` puts it in a request, and a line beginning with `###` begins another
one, the words after it naming it.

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

### Environments

`http-client.env.json`, in the folder of the file or the nearest above it in the project, names environments:
`{"dev": {"host": "http://127.0.0.1:8000"}}`. The words above a request then read "With: dev", and a click on them lists the
environments. `http-client.private.env.json` wins over it, name by name.

### The answer

The answer reads as JSON with its indentation, or as what it is when it is a picture; Headers and What was sent stand beside it,
with what proves who asked hidden.

### Limits

- **A value nobody gives** stops the request, and its name is said.
- **A JetBrains script** beside a request is not run.
- **A redirect to another server** gets none of what may prove who asks, and no body: the answer is then the redirect itself.

Agents: they send one with `http.send`, and you are asked each time: the question says where it goes, what goes along, and which private values it uses.
