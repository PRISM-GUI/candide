# Candide first slice Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The core of five nouns plus the command registry, a Meson plugin and a Python language
plugin over a language server, so that Candide shows diagnostics, jumps to definitions, hovers and
completes in Python files, and the same commands answer the palette, a Jupyter kernel and agents over MCP.

**Architecture:** Plain Python services (`Workspace`, `Documents`, `CodeModel`, `Facts`, `Panels`,
`Commands`) gathered in one `Core`; features are plugins found through the `candide.plugins` entry
point group. Everything below the UI is headless and tested without PRISM; the UI tasks at the end
consume PRISM APIs listed under "Needs from PRISM", built in a separate PRISM plan.

**Tech Stack:** Python >= 3.11, PRISM (`prism-gui`, `import prism`), duckdb, pydantic 2, pygls 2
(its `LanguageClient`) with lsprotocol, basedpyright (the Python language server), mcp (FastMCP,
streamable HTTP), IPython (an in-process shell on its own thread, JupyQt's pattern), watchfiles, pytest.

**Spec:** `docs/superpowers/specs/2026-11-30-candide-architecture-design.md`

## Global Constraints

- Python >= 3.11. Dependencies go in `pyproject.toml` `[project.dependencies]`; test-only ones in the `test` extra.
- Plugins never import each other; they meet through `Core`.
- A location is a workspace-relative POSIX path plus a range in lines and UTF-16 columns (LSP's convention), 0-based.
- Facts carry the document version they were computed on.
- Every command is a typed function; read-only commands are open to agents, mutating ones are refused over MCP in this slice.
- No subprocess for anything Meson already writes to disk: read `meson-info/*.json`.
- Language bundles are TOML data files in `src/candide/languages/`.
- Desktop only. Run the tests with `python -m pytest`; the UI tasks need a PRISM build on `PYTHONPATH`.

## Review Focus

1. A line with characters outside the BMP (an emoji) or non-ASCII: positions convert between PRISM's bytes and LSP's UTF-16 without drift. → Task 1.
2. The language server is missing or dies: Candide keeps editing, says so once, and restarts the server on the next open. → Task 8.
3. Diagnostics for an older version arrive after a newer edit: they are kept with their version, and the view can tell them stale. → Tasks 2 and 9.
4. An agent sends SQL that writes (`DROP TABLE facts`): refused, the facts intact. → Task 2 (and Task 11 over MCP).
5. A Meson project with no build folder yet, or a stale one: the workspace still opens, with no active build folder. → Task 6.

---

### Task 1: Package skeleton, locations and position conversion

**Files:**
- Modify: `pyproject.toml` (dependencies: `duckdb>=2`, `pydantic>=2`, `pygls>=2`, `lsprotocol`, `basedpyright`, `mcp>=2`, `ipython>=9`, `watchfiles>=1`; test extra: `pytest`, `pytest-timeout`)
- Create: `src/candide/core/__init__.py`, `src/candide/core/location.py`
- Test: `tests/core/test_location.py`

**Interfaces:**
- Produces: `Position(line: int, character: int)` and `Range(start: Position, end: Position)` (frozen dataclasses, UTF-16 characters); `Location(path: str, range: Range)`; `utf16_to_byte(line_text: str, character: int) -> int`; `byte_to_utf16(line_text: str, byte: int) -> int` (byte = UTF-8 offset, as PRISM's `{block, byte}` positions).

- [ ] **Step 1: Write the failing tests**

```python
def test_ascii_is_the_same_both_ways():
    assert utf16_to_byte("hello", 3) == 3 and byte_to_utf16("hello", 3) == 3

def test_emoji_counts_two_utf16_units_and_four_bytes():
    line = "a😀b"
    assert utf16_to_byte(line, 3) == 5   # after the emoji
    assert byte_to_utf16(line, 5) == 3

def test_accented_letter_is_one_unit_two_bytes():
    assert utf16_to_byte("é=1", 1) == 2 and byte_to_utf16("é=1", 2) == 1

def test_positions_past_the_end_clamp_to_the_line_end():
    assert utf16_to_byte("ab", 10) == 2 and byte_to_utf16("ab", 10) == 2
```

- [ ] **Step 2: Run them to see them fail** — `python -m pytest tests/core/test_location.py -v`: import error.
- [ ] **Step 3: Implement** the dataclasses and the two functions in `location.py` (walk the string by code point; a code point above U+FFFF is 2 units).
- [ ] **Step 4: Run them to see them pass.**
- [ ] **Step 5: Commit** — `feat(core): locations, and positions between PRISM bytes and LSP UTF-16`

### Task 2: Facts in DuckDB

**Files:**
- Create: `src/candide/core/facts.py`
- Test: `tests/core/test_facts.py`

**Interfaces:**
- Consumes: `Location`, `Range`, `Position` (Task 1).
- Produces: `Fact(kind: str, location: Location, source: str, version: int | None, message: str = "", value: float | None = None, data: dict | None = None)`; `class Facts` with `__init__(self, path: pathlib.Path | None)` (None: in memory), `replace(self, source: str, path: str, facts: list[Fact]) -> None` (drops that source's facts for that file, inserts the new ones, then notifies), `of(self, path: str, kind: str | None = None) -> list[Fact]`, `query(self, sql: str) -> list[dict]` (read-only), `to_pandas(self, sql: str)`, `observe(self, callback: Callable[[str], None]) -> Callable[[], None]` (called with the changed path; returns an unsubscribe).
- One table `facts(kind, path, start_line, start_char, end_line, end_char, source, version, message, value DOUBLE, data JSON)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_replace_swaps_one_sources_facts_for_one_file(tmp_path): ...
    # two sources on a.py, one on b.py; replace("lsp", "a.py", [new]) leaves the other source and b.py
def test_facts_keep_their_version(): ...  # of("a.py")[0].version == 7
def test_query_returns_rows_as_dicts(): ...  # query("select count(*) as n from facts") == [{"n": 2}]
def test_query_refuses_writes():
    with pytest.raises(PermissionError):
        facts.query("DROP TABLE facts")
    assert facts.of("a.py")   # still there
def test_observers_hear_the_changed_path(): ...
def test_facts_survive_a_reopen(tmp_path): ...  # Facts(tmp_path/"f.duckdb") written, closed, reopened
```

- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.** Reads go through a second connection opened `read_only=True` on file databases; for the in-memory one, accept only statements DuckDB classifies as SELECT (`duckdb` `extract_statements` + `StatementType.SELECT`), else `PermissionError`. Do both checks for file databases.
- [ ] **Step 4: Run them to see them pass.**
- [ ] **Step 5: Commit** — `feat(core): facts in DuckDB, read-only queries`

### Task 3: The command registry

**Files:**
- Create: `src/candide/core/commands.py`
- Test: `tests/core/test_commands.py`

**Interfaces:**
- Produces: `class Commands` with `command(self, name: str, *, mutating: bool = False)` (decorator; the function's type hints define its arguments), `run(self, name: str, **args) -> Any` (validates args with a pydantic model built from the signature), `list(self) -> list[CommandInfo]`, `CommandInfo(name: str, doc: str, mutating: bool, schema: dict)` (`schema`: the JSON schema of the arguments, from `pydantic.create_model`).

- [ ] **Step 1: Write the failing tests**

```python
def test_a_registered_command_runs_with_validated_arguments():
    @commands.command("demo.add")
    def add(a: int, b: int = 1) -> int:
        """Adds."""
        return a + b
    assert commands.run("demo.add", a="2") == 3        # coerced by pydantic
def test_bad_arguments_raise_a_validation_error(): ...  # run("demo.add", a="x") -> pydantic.ValidationError
def test_list_gives_name_doc_mutating_and_schema(): ...  # schema["properties"]["a"]["type"] == "integer"
def test_unknown_command_raises_key_error(): ...
def test_a_name_registered_twice_is_refused(): ...      # ValueError
```

- [ ] **Steps 2-5:** fail, implement, pass, commit — `feat(core): the command registry`

### Task 4: Core, plugins and documents

**Files:**
- Create: `src/candide/core/core.py`, `src/candide/core/documents.py`, `src/candide/core/panels.py`, `src/candide/core/code_model.py`, `src/candide/core/plugins.py`
- Modify: `pyproject.toml` (`[project.entry-points."candide.plugins"]` gets the slice's plugins as they land)
- Test: `tests/core/test_core.py`, `tests/core/test_documents.py`, `tests/core/test_code_model.py`

**Interfaces:**
- Produces:
  - `Document(path: str, language: str, text: str, version: int)`; `class Documents` with `open(self, path: str) -> Document` (reads the file, language from the bundles' patterns, version 0), `change(self, path: str, text: str) -> Document` (version + 1), `close(self, path: str)`, `get(self, path: str) -> Document | None`, `observe(self, callback: Callable[[str, Document | None], None])` (event: `"open" | "change" | "close"`).
  - `class CodeModel` with `add_provider(self, language: str, provider: CodeProvider)`, and `definition(self, loc: Location) -> list[Location]`, `hover(self, loc: Location) -> str | None`, `completions(self, loc: Location) -> list[Completion]` that ask the provider of the document's language (none: empty). `CodeProvider` is a `typing.Protocol` with those three methods. `Completion(label: str, insert: str = "", detail: str = "")` (PRISM's `text::Completion` fields).
  - `class Panels`: dock panels, as PRISM's `vb.dock` takes them. `add(self, name: str, title: str, build: Callable[[object], None], area: str = "right")` (`build(vb)` fills the panel; `area` in `"left" | "center" | "right" | "bottom"` places it in the default layout), `entries(self) -> list[tuple[str, str, Callable]]` (for `vb.dock`), `default_layout(self)` (a `prism.dock_split` of `prism.dock_group`s by area: left, center, right side by side, bottom under them; built only when `prism` imports). A name added twice raises `ValueError`.
  - `Core(workspace, documents, code_model, facts, panels, commands, languages)`; `load_plugins(core: Core, names: list[str] | None = None) -> list[str]` (entry point group `candide.plugins`; each entry point is a callable `activate(core: Core) -> None`; a plugin that raises is skipped and reported, the others load).
- Consumes: `Facts` (2), `Commands` (3), `Workspace` (5) and `Languages` (7) are injected; for this task's tests use `Workspace(tmp_path)` and a `Languages` with only the Python bundle once Tasks 5 and 7 exist, or stand-ins before.

- [ ] **Step 1: Write the failing tests** — `test_change_bumps_the_version`, `test_observers_hear_open_change_close`, `test_code_model_asks_the_provider_of_the_documents_language`, `test_no_provider_gives_empty_answers`, `test_a_failing_plugin_does_not_stop_the_others` (register two fake entry points with `importlib.metadata` monkeypatched).
- [ ] **Steps 2-5:** fail, implement, pass, commit — `feat(core): Core, documents, code model, panels, plugin loading`

### Task 5: The workspace

**Files:**
- Create: `src/candide/core/workspace.py`
- Test: `tests/core/test_workspace.py`

**Interfaces:**
- Produces: `class Workspace` with `__init__(self, root: pathlib.Path)`, `files(self) -> list[str]` (relative POSIX paths, sorted; skips `.git`, `__pycache__`, `.venv`, and any folder containing `meson-info/`), `watch(self) -> None` / `stop(self)` (a `watchfiles` thread), `observe(self, callback: Callable[[set[str]], None])` (changed relative paths), `build_systems: list[BuildSystem]`, `active_build: BuildFolder | None`, `set_active_build(self, folder: BuildFolder | None)`, `observe_build(self, callback)`. `BuildSystem` Protocol: `name: str`, `folders(self) -> list[BuildFolder]`; `BuildFolder(path: pathlib.Path, name: str, compile_commands: pathlib.Path | None, python_paths: list[pathlib.Path])`.

- [ ] **Step 1: Write the failing tests** — `test_files_skip_vcs_caches_and_build_folders`, `test_a_new_file_is_reported_by_watch` (`pytest.mark.timeout(10)`), `test_active_build_starts_empty_and_notifies_on_change`.
- [ ] **Steps 2-5:** fail, implement, pass, commit — `feat(core): the workspace and build folders`

### Task 6: The Meson plugin

**Files:**
- Create: `src/candide/plugins/meson.py`
- Create: `tests/fixtures/meson_project/` (a `meson.build`, and `build/meson-info/` with hand-written `intro-targets.json`, `intro-tests.json`, `intro-buildoptions.json` holding one executable, one Python extension module whose output is `build/python/_ext.cpython-312-x86_64-linux-gnu.so`, and one test)
- Test: `tests/plugins/test_meson.py`

**Interfaces:**
- Consumes: `Workspace`, `BuildSystem`, `BuildFolder` (5), `Commands` (3).
- Produces: `activate(core)`: when `meson.build` is at the root, adds a `MesonBuild` to `core.workspace.build_systems` and makes the first folder active (by name, `builddir` first). `MesonBuild.folders()` reads `<folder>/meson-info/*.json` for every direct child folder holding `meson-info/`; `python_paths` = the output folders of targets whose `type` is `"shared module"` with a Python extension suffix; `compile_commands` = `<folder>/compile_commands.json` if present. Command `meson.tests() -> list[str]` (read-only).

- [ ] **Step 1: Write the failing tests** — `test_finds_the_build_folder_and_its_python_path`, `test_lists_tests`, `test_a_project_with_no_build_folder_has_none_active` (copy the fixture without `build/`), `test_a_broken_intro_file_is_skipped_not_fatal`.
- [ ] **Steps 2-5:** fail, implement, pass, commit — `feat(meson): build folders, Python paths and tests from meson-info`

### Task 7: Language bundles

**Files:**
- Create: `src/candide/core/languages.py`, `src/candide/languages/python.toml`
- Test: `tests/core/test_languages.py`

**Interfaces:**
- Produces: `Language(name: str, patterns: list[str], highlight: str, server: list[str] | None, server_settings: dict)` and `class Languages` with `load_builtin(cls) -> Languages` (every `*.toml` in `candide/languages`), `for_path(self, path: str) -> Language | None` (fnmatch on the file name).
- `python.toml`: `name = "python"`, `patterns = ["*.py", "*.pyi"]`, `highlight = "python"`, `server = ["basedpyright-langserver", "--stdio"]`.

- [ ] **Steps 1-5:** tests `test_python_files_map_to_python`, `test_unknown_files_map_to_none`; fail, implement, pass, commit — `feat(core): language bundles as TOML`

### Task 8: The LSP client

**Files:**
- Create: `src/candide/lsp/__init__.py`, `src/candide/lsp/session.py`
- Test: `tests/lsp/test_session.py` (needs `basedpyright-langserver` on PATH; `pytest.mark.timeout(60)`)

**Interfaces:**
- Consumes: `Location`, `Range`, `Position` (1), `Completion` (4).
- Produces: `class LspSession` with `__init__(self, command: list[str], root: pathlib.Path, settings: dict, on_diagnostics: Callable[[str, int | None, list[Diagnostic]], None], on_status: Callable[[str], None])`; `start(self)` (pygls `LanguageClient` on its own thread with its own asyncio loop; `initialize` with the root URI and `settings` as `initializationOptions` and `workspace/configuration` answers), `stop(self)`; `open(self, path, language, text, version)`, `change(self, path, text, version)` (full-text sync), `close(self, path)`; and blocking calls with a timeout: `definition(self, loc) -> list[Location]`, `hover(self, loc) -> str | None`, `completions(self, loc) -> list[Completion]`. `Diagnostic(range: Range, severity: str, message: str)` with `severity` in `"error" | "warning" | "info" | "hint"`. A server that is missing or exits: `on_status("python language server unavailable: <reason>")` once, calls return empty, and the next `open` tries a restart.

- [ ] **Step 1: Write the failing tests** (a tmp project with `a.py` = `x: int = "a"\ndef f():\n    return 1\nf()\n`):

```python
def test_diagnostics_arrive_for_a_type_error(): ...   # one "error" on line 0, version 0
def test_definition_of_a_call_points_at_the_def(): ...  # loc of "f" on line 3 -> line 1
def test_hover_names_the_function(): ...                # "def f()" in the hover text
def test_completions_include_a_local_name(): ...       # "f" among labels after typing "f" on a new line
def test_a_missing_server_reports_once_and_answers_empty(): ...  # command ["no-such-server"]
```

- [ ] **Steps 2-5:** fail, implement, pass, commit — `feat(lsp): a language server session on its own thread`

### Task 9: The Python language plugin

**Files:**
- Create: `src/candide/plugins/python_lang.py`
- Test: `tests/plugins/test_python_lang.py` (needs basedpyright; timeout 60)

**Interfaces:**
- Consumes: `Core` and its services (4, 5, 7), `LspSession` (8), `Facts.replace` (2).
- Produces: `activate(core)`: one `LspSession` per workspace for Python, started lazily on the first Python document; forwards `Documents` open/change/close; writes diagnostics as facts (`kind="diagnostic"`, `source="lsp:python"`, `version` from the server, `message`, `data={"severity": ...}`) through `Facts.replace`; registers itself as the `CodeModel` provider for `"python"`; passes the active build folder's `python_paths` as basedpyright's `python.analysis.extraPaths`, and restarts the session when the active build folder changes. Commands: `diagnostics.list(path: str | None = None) -> list[dict]` (read-only), `facts.query(sql: str) -> list[dict]` (read-only).

- [ ] **Step 1: Write the failing tests** — `test_opening_a_file_fills_diagnostic_facts`, `test_an_edit_replaces_them_with_the_new_versions`, `test_definition_goes_through_the_code_model`, `test_extra_paths_follow_the_active_build_folder` (a fixture module in a fake build folder's python path resolves: no "import could not be resolved" diagnostic).
- [ ] **Steps 2-5:** fail, implement, pass, commit — `feat(python): diagnostics as facts, definitions, hover, completion`

### Task 10: The kernel

The pattern JupyQt proved in SciQLop (https://github.com/SciQLop/jupyqt, `src/jupyqt/kernel/thread.py`
and `shell.py`): no ipykernel, no ZMQ. An `InteractiveShell` subclass lives on its own thread with an
asyncio loop; everything reaches it through that thread; an interrupt is an async exception raised
in the thread with `ctypes.pythonapi.PyThreadState_SetAsyncExc`. Read those two files first and
follow them. (jupyqt itself requires PySide6, so Candide copies the pattern instead of depending on it.)

**Files:**
- Create: `src/candide/kernel.py`
- Test: `tests/test_kernel.py` (timeout 30)

**Interfaces:**
- Consumes: `Core`.
- Produces: `class Kernel` with `__init__(self, core: Core)` (creates the shell on the calling thread, so magics and completers register there, with `core` and `run = core.commands.run` in its namespace; `enable_gui` is a no-op), `start(self)`, `stop(self)`, `execute(self, code: str, timeout: float | None = None) -> CellResult` (runs on the kernel thread; `CellResult(stdout: str, stderr: str, result: str | None, error: str | None)`), `complete(self, code: str, cursor: int) -> list[str]`, `interrupt(self)`. The console panel (Task 12) talks to it directly; attaching an outside Jupyter front end is out of this slice.

- [ ] **Step 1: Write the failing tests** — `test_a_cell_runs_a_command` (`execute("run('demo.add', a=2)").result == "3"`), `test_output_is_captured` (`print('hi')` → stdout `"hi\n"`), `test_an_error_is_reported_not_raised` (`1/0` → `error` mentions ZeroDivisionError), `test_interrupt_stops_a_long_cell` (`while True: pass` interrupted within 2 s, then `execute("1+1").result == "2"`), `test_completion_offers_core` (`"co"` → `"core"` among results).
- [ ] **Steps 2-5:** fail, implement, pass, commit — `feat(kernel): an IPython shell on its own thread, JupyQt's pattern`

### Task 11: The MCP server

**Files:**
- Create: `src/candide/mcp_server.py`
- Test: `tests/test_mcp_server.py`

**Interfaces:**
- Consumes: `Commands.list`, `Commands.run` (3).
- Produces: `start_mcp(core: Core, port: int = 0) -> str` (FastMCP over streamable HTTP on 127.0.0.1, its own thread; returns the URL, e.g. `http://127.0.0.1:43211/mcp`). Every command becomes a tool with its schema. A mutating command answers "refused: needs the user's approval" without running.

- [ ] **Step 1: Write the failing tests** with the `mcp` client: `test_tools_list_the_commands`, `test_a_read_only_tool_runs`, `test_a_mutating_tool_is_refused`, `test_facts_query_refuses_writes_over_mcp` (`DROP TABLE facts` comes back as an error, the facts intact).
- [ ] **Steps 2-5:** fail, implement, pass, commit — `feat(mcp): the command registry as MCP tools`

### Task 12: The window (needs PRISM, see below)

**Files:**
- Modify: `src/candide/app.py`, `src/candide/__main__.py` (`candide [FOLDER]`, default `.`; starts the core, plugins, kernel and MCP server, prints the MCP URL)
- Test: `tests/test_app.py` (headless PRISM; skipped without `prism`)

**Interfaces:**
- Consumes: everything above, and from PRISM: `tree.on_select`, `doc.set_language`, `doc.set_marks`, `doc.caret`/`doc.set_caret`, `doc.set_completer`, `doc.set_hover`.
- Produces: a window that is one PRISM dock (`vb.dock(layout, core.panels.entries())`, the layout a `prism.dock_layout` whose value is saved to and restored from `<workspace>/.candide/layout.json`): the file tree (left), the editor (center), the diagnostics list and a console panel with a `Kernel` prompt (bottom), each a panel registered through `Panels.add`; and a command palette (Ctrl+Shift+P: a popup with a text field filtering `Commands.list()`, Enter runs the command; its result in the status line).

- [ ] **Step 1: Write the failing tests** — `test_selecting_a_file_opens_it` (simulate `on_select`), `test_diagnostics_become_marks` (a fact for line 0 → `set_marks` received a mark on line 0), `test_go_to_definition_moves_the_caret` (F12), `test_palette_lists_and_runs_a_command`.
- [ ] **Steps 2-5:** fail, implement, pass, commit — `feat(app): the window: tree, editor with diagnostics, definitions, hover, completion, palette`

## Needs from PRISM (a separate PRISM plan, before Task 12)

The Python binding's additions, in PRISM's terms (`{block, byte}` positions; Candide converts):

- `tree.on_select(callback)`: called with the node id when a row is picked.
- `doc.set_language(name)`: the highlighter of a code editor showing `doc` changes.
- `doc.set_marks(marks)`: marks are `(block, begin_byte, end_byte, kind, message)` with kind
  `"error" | "warning" | "info"`, drawn as a squiggle under the range and a dot in the gutter, the
  message as a tooltip; replaces the previous marks.
- `doc.caret() -> (block, byte)` and `doc.set_caret(block, byte)` (scrolls to it).
- `doc.set_completer(fn(block, byte) -> list[tuple[label, insert, detail]])` over PRISM's `Completer`.
- `doc.set_hover(fn(block, byte) -> str | None)`: a tooltip after the pointer rests on text.
