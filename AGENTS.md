# AGENTS.md

For whoever changes Candide's code, a person or an agent. What Candide does is in [the manual](docs/manual/README.md).

## Where things are

| Folder of `src/candide` | Holds |
| --- | --- |
| `core/` | what needs no window and no tool: files, settings, trust, facts, commands, documents |
| `plugins/` | one tool or one subject each: git, Meson, debugging, pytest, a board |
| `ui/` | the window. `app.py` makes it from parts, each a class that holds the window as `w` |
| `agents/`, `manager/` | the sessions of AI agents, and the agent that leads others |
| `lsp/`, `dap/` | the two protocols: language servers, debuggers |
| `languages/`, `builds/`, `versions/`, `boards/`, `agents/*.toml`, `charts.toml` | data: see [Extending Candide](docs/manual/extending.md) |
| `debug_helper/`, `hdl_helper/`, `science_helper/`, `notebook_helper/`, `pytest_reporter/` | what runs in the user's own Python: standard library only, Python 3.8 |

`core.Core` holds it together: a plugin's `activate(core)` registers commands, facts, panels and checks, and gives back what stops it.
Plugins do not import each other's window parts, and `core/` does not import `ui/`.

## Before writing code

1. **Is it data?** A language, a board, a build system, a version control, an agent, a chart, a key: a TOML file, with no code.
2. **Is it a widget?** One that another application could use belongs in [PRISM](https://github.com/PRISM-GUI/PRISM), with its Python binding and its page.
3. **Is it there already?** Reading a project's file, running a program, finding one, a question before an action: `core/` has each once.

A build system says what it can do in one place, the table of `core/build_system.py`. Never compare names of build systems elsewhere: ask that table.

## Rules that a review checks

**Trust**

- Nothing of a project starts a program by itself, nor when it is opened, in a folder the user does not trust.
- A project names a board, a tool or a version, never a command. A text of the project that goes into a command matches a strict pattern, after `--`.
- A project's file is read with `core.files.read_regular`, a path of the project is checked with `names_a_project_file`.
- What an agent asks for that changes something is a `mutating=True` command: the user is asked first, and the question names all that it allows.
- No regular expression that can backtrack for long on a text of the project.

**Threads**

- The window's code runs on one thread. A worker gives its result back with `window._post(call)`, or `core.post(call)` in a plugin.
- What reads the disk, runs a program or asks a server is on a worker. A window that waits is a bug.
- Nothing slow is imported when a window opens (`tests/test_opening.py` says what).

**Words**

- Short plain sentences that say what happened and what to do. No jargon, no blame.
- A menu path in a text (`Build > Load into the Board`) must exist: `tests/ui/test_menus.py` looks for each in the menus.
- One line offers to help, once: refused, it does not come back in that project.

**Code**

- Small functions at one level, named for what they do. A comment says why, never what.
- What is simple on purpose has a comment `simplify:` that names its limit and the way out.
- What is kept for a project is in `core.persist_dir`, in a file named `*.kept`.

## Tests

```sh
pip install -e . --no-deps      # with a PRISM that has what main uses
python -m pytest -n 8
```

- A bug has a test that fails first. A feature has one of the window too (`tests/test_app_*.py`): a headless PRISM app, driven as the user would.
- A test waits for something to be true, not for some time. It passes on a slow computer.
- Lint: `ruff check --isolated --select F,E9 --ignore F811,F401 src/candide tests`.

## The pictures of the manual

`docs/pictures/take.py` takes them: it opens the real Candide on a display of its own, does what the picture shows, and grabs the window.

```sh
python docs/pictures/take.py                    # all of them, some minutes
python docs/pictures/take.py debugging-stop     # one
python docs/pictures/take.py --list
```

- It needs Linux with Xvfb, git, uv, a C++ compiler, Meson, clangd and gdb, and `pip install pillow python-xlib` beside Candide.
- A scene of `docs/pictures/scenes.py` is one picture: its project, its size, and what is done in the window. The projects are in
  `docs/pictures/demo`. A new picture is a new scene.
- Take them again at a release, when the window changed. Look at each one before you commit it: no panel is empty, no word is cut, and
  nothing tells of your own computer. One that fails is saved as `failed-NAME.png`.
- `data.png`, `editor.png` and `review.png` are older and were taken by hand. The pages of old releases on PyPI show them: leave them there.

## With a change

- What the user sees is in `docs/release-notes/next.md`, a line or two, and on its page of the manual.
- What was left undone is in `docs/unfinished.md`, with why. It is a list to empty.
