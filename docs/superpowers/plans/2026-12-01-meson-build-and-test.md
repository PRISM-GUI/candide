# Meson part 1: build folders, machine files, Build and Test — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Candide sets up Meson build folders with machine files, builds and tests the active one, streams the output into a Build panel, and turns compiler errors and test results into facts (Problems, editor marks).

**Architecture:** A `Runner` (local subprocess now, remote later) runs every command and reads every build-folder file. The Meson plugin (core, no UI) parses `meson-info/`, runs `meson setup/compile/test`, writes facts and streams lines to a core `Output` hub. The window (app.py) shows the hub in a Build panel, adds a Build menu and a setup popup.

**Tech Stack:** Python ≥ 3.12, prism-gui ≥ 0.1.9, Meson (CLI) and ninja, pytest.

**Spec:** `docs/superpowers/specs/2026-12-01-meson-integration-design.md` (parts "Runner", "The Meson model", "Build folders and machine files", "Build and test", "Layout"). Parts 2–4 (introspection panel, wraps, clangd) are later plans.

## Global Constraints

- The Meson plugin and the runner import nothing from `prism`: UI lives in `src/candide/app.py` and `src/candide/ui/`.
- Every action is a command in `core.commands` (palette, kernel, MCP). Commands block until done and return a result; callers are already off the UI thread.
- State reaches the UI thread only through `core.post(callable)`.
- Facts: build diagnostics use `source="meson.build"`, `kind="diagnostic"`, `data={"severity": "error"|"warning"|"note"}`; test results use `source="meson.test"`, `kind="test"`.
- Lines and columns in facts are 0-based (LSP convention, `candide.core.location`); compiler output is 1-based.
- Plugins never walk the workspace; `meson-info/` is re-read after each command the plugin runs and on start.
- One command at a time per build folder: a new build/test cancels a running compile/test; `setup` and `configure` are never cancelled, the next command waits.
- Tests run on the Coder workspace: rsync `-e coder-rsh` to `~/candide`, then `cd ~/candide && PYTHONPATH=$HOME/PRSIM/builddir/python:src .cvenv/bin/python -m pytest -q <tests>`. One test run at a time.

## Review Focus

1. A compiler line whose file is outside the workspace (`/usr/include/...`) — kept absolute, still listed, never crashes the parser. (Task 4)
2. A build folder Meson has not finished configuring (no `meson-info/`, or a partial one) — the model is empty, no traceback. (Task 3)
3. Output with no trailing newline, and a non-UTF-8 byte from a compiler — the last line is still delivered, bad bytes replaced. (Task 1)
4. Cancelling a build kills ninja's children too, so no compiler keeps running. (Task 1)
5. A second build started while one runs — the first is cancelled and its result says so; the facts are those of the second. (Task 6)

---

## File Structure

- Create `src/candide/core/runner.py` — `Runner` protocol, `RunHandle`, `LocalRunner`.
- Create `src/candide/core/output.py` — `Output` hub: runs started, lines, finished.
- Modify `src/candide/core/core.py` — `core.runner`, `core.output`, `core.post` / `core.set_poster`.
- Create `src/candide/plugins/meson_model.py` — pure parsing of a build folder into `MesonModel`.
- Create `src/candide/plugins/compiler_output.py` — pure GCC/clang line parser → `Fact`s.
- Modify `src/candide/plugins/meson.py` — commands, facts, persistence of the active folder.
- Create `src/candide/ui/build_log.py` — pure: the Build panel's lines (cap, jump targets).
- Modify `src/candide/app.py` — Build panel, Build menu, setup popup.
- Tests: `tests/core/test_runner.py`, `tests/core/test_output.py`, `tests/plugins/test_meson_model.py`, `tests/plugins/test_compiler_output.py`, `tests/plugins/test_meson.py` (extend), `tests/ui/test_build_log.py`, `tests/test_app.py` (extend), fixture `tests/fixtures/c_project/` (a two-file C project, one test).

---

### Task 1: The runner

**Files:** Create `src/candide/core/runner.py`; Test `tests/core/test_runner.py`

**Interfaces — Produces:**
- `class RunHandle`: `wait(timeout: float | None = None) -> int` (exit code; `-1` when cancelled), `cancel() -> None`, `cancelled: bool`.
- `class Runner(Protocol)`: `run(argv: list[str], cwd: pathlib.Path, on_line: Callable[[str], None]) -> RunHandle`; `read_text(path: pathlib.Path) -> str | None`.
- `class LocalRunner(Runner)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_lines_arrive_in_order_stdout_and_stderr_merged(tmp_path):
    lines = []
    handle = LocalRunner().run([sys.executable, "-c",
        "import sys; print('a'); sys.stderr.write('b\\n'); sys.stderr.flush(); print('c', end='')"],
        tmp_path, lines.append)
    assert handle.wait(10) == 0
    assert lines == ["a", "b", "c"]          # the last line, with no newline, too

def test_a_bad_byte_is_replaced(tmp_path):
    lines = []
    LocalRunner().run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'x\\xff\\n')"],
                      tmp_path, lines.append).wait(10)
    assert lines == ["x�"]

def test_the_exit_code_is_returned(tmp_path):
    assert LocalRunner().run([sys.executable, "-c", "raise SystemExit(3)"], tmp_path, lambda _: None).wait(10) == 3

def test_cancel_stops_the_command_and_its_children(tmp_path):
    marker = tmp_path / "child-alive"
    script = ("import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', "
              f"'import time, pathlib; time.sleep(1.5); pathlib.Path({str(marker)!r}).write_text(\"x\")']); time.sleep(30)")
    handle = LocalRunner().run([sys.executable, "-c", script], tmp_path, lambda _: None)
    time.sleep(0.5)
    handle.cancel()
    assert handle.wait(10) == -1 and handle.cancelled
    time.sleep(2)
    assert not marker.exists()

def test_read_text_of_a_missing_file_is_none(tmp_path):
    assert LocalRunner().read_text(tmp_path / "nope.json") is None
```

- [ ] **Step 2: Run them; expect ImportError.**
- [ ] **Step 3: Implement.** `subprocess.Popen(argv, cwd=cwd, stdout=PIPE, stderr=STDOUT, start_new_session=True)`; a daemon thread reads `stdout` line by line, decodes UTF-8 with `errors="replace"`, strips the line ending, calls `on_line`. `cancel()` sends `SIGTERM` to the process group (`os.killpg`), then `SIGKILL` after 3 s. `read_text` returns `None` on `OSError`, decodes with `errors="replace"`. → skipped: Windows process groups, add when Windows is a target.
- [ ] **Step 4: Run; expect PASS.**
- [ ] **Step 5: Commit** `feat(core): a runner for commands: lines streamed, cancel kills the whole group`.

---

### Task 2: The output hub and `core.post`

**Files:** Create `src/candide/core/output.py`; Modify `src/candide/core/core.py`; Test `tests/core/test_output.py`

**Interfaces — Produces:**
- `class Output`: `start(title: str) -> int` (run id), `write(run: int, lines: list[str])`, `finish(run: int, summary: str)`, `observe(callback: Callable[[OutputEvent], None]) -> Callable[[], None]`.
- `@dataclass(frozen=True) class OutputEvent`: `run: int`, `kind: Literal["start", "lines", "finish"]`, `title: str = ""`, `lines: tuple[str, ...] = ()`, `summary: str = ""`.
- `Core.runner: Runner` (a `LocalRunner` by default), `Core.output: Output`, `Core.post(call: Callable[[], None]) -> None`, `Core.set_poster(poster: Callable[[Callable[[], None]], None]) -> None`. Without a poster, `post` calls at once.

- [ ] **Step 1: Failing tests:** `test_observers_see_start_lines_finish_in_order` (events equal the three `OutputEvent`s, run ids from 1); `test_post_calls_at_once_without_a_poster`; `test_post_goes_through_the_poster` (a poster appending to a list; nothing runs until the list is drained).
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.** Observer exceptions are logged, as `Core.set_status` does. In `app.py`, `_Window.__init__` calls `core.set_poster(self._post)` (the window's existing queue).
- [ ] **Step 4: Run; expect PASS.** Run `tests/test_app.py` too (the poster is wired).
- [ ] **Step 5: Commit** `feat(core): an output hub for tools, and core.post for plugins`.

---

### Task 3: The Meson model

**Files:** Create `src/candide/plugins/meson_model.py`; Test `tests/plugins/test_meson_model.py` (fixture: extend `tests/fixtures/meson_project/builddir/` with `meson-private/cmd_line.txt` and `meson-logs/testlog.json`)

**Interfaces — Produces:**
- `@dataclass(frozen=True) class Target`: `name: str`, `type: str`, `id: str`, `filenames: tuple[str, ...]`.
- `@dataclass(frozen=True) class Test`: `name: str`, `suites: tuple[str, ...]`.
- `@dataclass(frozen=True) class TestResult`: `name: str` (without the `project:` prefix), `result: str` (`"OK" "FAIL" "SKIP" "TIMEOUT" "EXPECTEDFAIL" "UNEXPECTEDPASS" "ERROR"`), `duration: float`.
- `@dataclass(frozen=True) class MesonModel`: `folder: pathlib.Path`, `targets: tuple[Target, ...]`, `tests: tuple[Test, ...]`, `native_files: tuple[str, ...]`, `cross_files: tuple[str, ...]`, `results: tuple[TestResult, ...]`.
- `read_model(folder: pathlib.Path, read_text: Callable[[pathlib.Path], str | None]) -> MesonModel`.

- [ ] **Step 1: Failing tests:**
  - `test_targets_and_tests_come_from_the_introspection_files` (fixture names).
  - `test_machine_files_come_from_the_setup_record`: `cmd_line.txt` with `[properties]\ncross_file = ['/x/arm.ini']\nnative_file = ['/x/gcc.ini', '/x/ccache.ini']` → `cross_files == ("/x/arm.ini",)`, `native_files == ("/x/gcc.ini", "/x/ccache.ini")`.
  - `test_results_come_from_the_test_log`: two JSON lines `{"name": "proj:a", "result": "OK", "duration": 0.5, ...}` and `"proj:b"`/`"FAIL"` → two `TestResult`s named `a`, `b`.
  - `test_an_unfinished_folder_gives_an_empty_model`: a folder with no `meson-info/` and one with a truncated `intro-targets.json` → empty tuples, no exception.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.** `cmd_line.txt` with `configparser` (`interpolation=None`), list values with `ast.literal_eval`; anything unreadable gives `()`. The existing `_read_json`, `_python_paths` and `_test_names` in `meson.py` move here and use `read_text`.
- [ ] **Step 4: Run; expect PASS** (and `tests/plugins/test_meson.py` still passes).
- [ ] **Step 5: Commit** `feat(meson): a model of a build folder from its introspection files`.

---

### Task 4: Compiler output to facts

**Files:** Create `src/candide/plugins/compiler_output.py`; Test `tests/plugins/test_compiler_output.py`

**Interfaces — Produces:** `diagnostics(lines: Iterable[str], build_folder: pathlib.Path, root: pathlib.Path) -> list[Fact]` (source `"meson.build"`, version `None`).

- [ ] **Step 1: Failing tests** (root `/w`, build folder `/w/builddir`):
  - `"../src/a.cpp:12:5: error: 'x' was not declared"` → one fact, path `src/a.cpp`, start `Position(11, 4)`, severity `error`, message `'x' was not declared`.
  - a `warning:` line; `"fatal error:"` maps to `error`.
  - `"/usr/include/v.h:3:1: note: declared here"` right after an error → no fact of its own; the error's `data["notes"] == ["/usr/include/v.h:3:1: declared here"]`.
  - an error in `/usr/include/v.h` → its fact's path stays `/usr/include/v.h`.
  - `"[3/14] Compiling C++ object ..."`, `"ninja: build stopped"` → no facts; a line `"a.cpp:3: error: x"` (no column) → column 0.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement** with one regex: `^(?P<file>[^:\s][^:]*):(?P<line>\d+):(?:(?P<col>\d+):)? (?P<sev>fatal error|error|warning|note): (?P<msg>.*)$`. Paths: relative ones resolved against `build_folder`, then made relative to `root` when inside it (`PurePosixPath` text). → skipped: MSVC format, add with Windows. → skipped: linker errors (no file:line) stay in the Build panel only, since Problems lists one file's facts; add a whole-workspace Problems view in part 2.
- [ ] **Step 4: Run; expect PASS.**
- [ ] **Step 5: Commit** `feat(meson): GCC and clang errors become facts`.

---

### Task 5: Build folders, machine files, setup and the saved active folder

**Files:** Modify `src/candide/plugins/meson.py`; Test `tests/plugins/test_meson.py`; Fixture `tests/fixtures/c_project/` (`meson.build`: `project('c', 'c')`, `executable('hello', 'hello.c')`, `test('hello', exe)`; `hello.c` that compiles).

**Interfaces:**
- Consumes: `Runner`, `Output`, `core.post` (Tasks 1–2), `read_model` (Task 3).
- Produces (commands; each returns the dataclass shown):
  - `meson.folders() -> list[str]`; `meson.select(name: str) -> str` (the active folder's name; saved to `<persist_dir>/meson.json` as `{"active": name}` and restored by `activate`).
  - `meson.setup(name: str, buildtype: str = "debug", native_files: list[str] = [], cross_files: list[str] = [], options: list[str] = []) -> RunResult` — runs `meson setup <name> --buildtype=<t> --native-file … --cross-file … -D<opt>…` in the workspace root; on success the new folder becomes active.
  - `meson.machine_template(name: str) -> str` — writes `.candide/machines/<name>.ini` (a `[binaries]` section with `c`, `cpp`, `ar`, `strip`, `pkg-config` found by `shutil.which`, missing ones left out) unless it exists, and returns its workspace-relative path.
  - `@dataclass(frozen=True) class RunResult`: `command: str`, `exit_code: int`, `cancelled: bool`, `seconds: float`, `errors: int = 0`, `warnings: int = 0`, `failed_tests: tuple[str, ...] = ()`.
- `MesonPlugin.model: MesonModel | None` — the active folder's model, re-read after each command (the window reads it).

- [ ] **Step 1: Failing tests:** `test_setup_creates_and_activates_a_folder` (real `meson setup` in a copy of `c_project`; skipped when `shutil.which("meson")` or a C compiler is missing; `RunResult.exit_code == 0`, `meson.folders()` holds it, `workspace.active_build.name == "build-debug"`); `test_setup_records_the_machine_files` (a native file from `machine_template`; afterwards `model.native_files` holds its absolute path); `test_the_active_folder_survives_a_restart` (two folders, `select` the second, a new core on the same root with the same `persist_dir` activates it); `test_the_template_names_only_found_tools` (monkeypatch `shutil.which` → only `cc` found → the file holds `c = '/usr/bin/cc'` and no `cpp`); `test_setup_streams_its_output` (an `Output` observer sees `start`, some `lines`, `finish`).
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.** A `MesonPlugin` class owns the per-folder lock (`threading.Lock` per folder name: setup/configure hold it; build/test take it after cancelling a running build/test, Task 6). Output lines are batched: the `on_line` callback appends to a list; a flush every 50 ms or 100 lines calls `core.output.write` through `core.post`.
- [ ] **Step 4: Run; expect PASS.**
- [ ] **Step 5: Commit** `feat(meson): set up build folders with machine files; the active one is remembered`.

---

### Task 6: Build and test commands

**Files:** Modify `src/candide/plugins/meson.py`; Test `tests/plugins/test_meson.py`; Fixture: `tests/fixtures/c_project/broken.c` (a file with one undeclared name, built only when the test copies it over `hello.c`).

**Interfaces — Produces (commands):** `meson.build() -> RunResult`, `meson.build_target(target: str) -> RunResult`, `meson.test() -> RunResult`, `meson.test_one(name: str) -> RunResult`, `meson.reconfigure() -> RunResult`. All on the active folder; `RunResult(exit_code=-1, cancelled=False, command="", ...)` with status "no build folder" set when there is none.

- [ ] **Step 1: Failing tests** (skipped without meson/cc):
  - `test_a_failed_build_puts_its_errors_in_the_facts`: broken copy → `result.exit_code != 0`, `result.errors == 1`, `core.facts.of("hello.c", "diagnostic")` has one fact with `source == "meson.build"`.
  - `test_a_fixed_build_clears_them`: then restore `hello.c`, build → no `meson.build` facts left anywhere (`facts.query("select count(*) n from facts where source = 'meson.build'")`).
  - `test_tests_report_their_results`: `meson.test()` → `exit_code == 0`, `failed_tests == ()`, a fact `kind == "test"`, `source == "meson.test"`, `message == "OK"`, `data["name"] == "hello"`; build facts untouched.
  - `test_a_second_build_cancels_the_first` (Review Focus 5): a runner fake whose first `run` blocks until cancelled → first result `cancelled is True`, second completes.
  - `test_without_a_build_folder_nothing_runs`: a workspace with no folder → `exit_code == -1`, `core.output` saw nothing.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.** `meson compile -C <folder> [target]`, `meson test -C <folder> [name] --print-errorlogs`, `meson setup --reconfigure <folder>`. After a compile: `facts.clear("meson.build")`, then one `facts.replace("meson.build", path, …)` per file from `diagnostics(...)` (Task 4) over all its lines. After a test: `facts.clear("meson.test")`, one fact per `TestResult` at the location of the workspace's `meson.build`, line 0 *(simplify: Meson gives no test location; point at the test's `test()` call when the introspection grows one)*. Then re-read the model. A test's facts must not be added on a cancelled run.
- [ ] **Step 4: Run; expect PASS.**
- [ ] **Step 5: Commit** `feat(meson): build and test the active folder; errors and results become facts`.

---

### Task 7: The Build panel and the Build menu

**Files:** Create `src/candide/ui/build_log.py`; Modify `src/candide/app.py`; Tests `tests/ui/test_build_log.py`, `tests/test_app.py`

**Interfaces:**
- Consumes: `Output` events (Task 2), the commands (Tasks 5–6), `compiler_output` regex (Task 4: expose `location_of(line: str, build_folder, root) -> tuple[str, int, int] | None`).
- Produces: `class BuildLog`: `apply(event: OutputEvent) -> None`, `lines: list[str]` (capped at `MAX_LINES = 5000`, oldest dropped, as the console), `target(index: int) -> tuple[str, int, int] | None` (path, 0-based line, 0-based column of a clickable line).

- [ ] **Step 1: Failing tests:**
  - `test_a_run_shows_its_title_lines_and_summary`: start "meson compile" / lines / finish "failed in 2.1 s, 1 error" → `lines == ["$ meson compile", "a", "b", "failed in 2.1 s, 1 error"]`.
  - `test_a_new_run_clears_the_last_one`.
  - `test_an_error_line_is_a_jump_target`: a line `../hello.c:3:5: error: x` → `target(i) == ("hello.c", 2, 4)`; a plain line → `None`.
  - App (headless, `tests/test_app.py` style): `test_the_build_menu_builds_and_the_panel_shows_it` — a fake `meson.build` command registered on the core writes to `core.output`; pressing `Ctrl+B` runs it on the command worker; the Build panel's list ends with its summary. `test_activating_an_error_line_opens_the_file_at_it`.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.** In `app.py`: `build_lines = prism.list_field([])`; `core.panels.add("build", "Build", self._build_build_panel, area="bottom")`; a `build_menu = prism.menu("&Build", [{"text": "&Build", "shortcut": "Ctrl+B"}, {"text": "Build Target…"}, {"text": "&Test", "shortcut": "Ctrl+T"}, {"text": "Run Test…"}, {"text": "Reconfigure"}, "-", {"text": "New Build Folder…"}, {"text": "Build Folder…"}])`; menu items run the commands on `self._runner` and show the `RunResult` in the status bar ("Build failed: 1 error"). "Build Target…", "Run Test…" and "Build Folder…" reuse the quick-open popup: rows from `MesonPlugin.model` (targets, tests) or `meson.folders()`, each row's action runs the command. Activating a Build line with a `target` opens the file and sets the caret, as `_go_to_hit` does. Bump `_LAYOUT_VERSION` only if a saved v3 layout hides the new panel (it should join the first group via `fitted`).
- [ ] **Step 4: Run; expect PASS.** Then the whole suite.
- [ ] **Step 5: Commit** `feat(app): a Build menu and panel: build, test, jump to an error`.

---

### Task 8: The setup popup

**Files:** Modify `src/candide/app.py`; Test `tests/test_app.py`

**Interfaces — Consumes:** `meson.setup`, `meson.machine_template` (Task 5); `prism.choose_files`.

- [ ] **Step 1: Failing test:** `test_new_build_folder_sets_it_up_with_the_chosen_machine_file` — headless: open the popup through its menu item, set `setup_name.value = "build-arm"`, set the native files list to one path (the field the "Add native file…" button fills), press the popup's "Set up" button (or call its handler) → a fake `meson.setup` command received `name="build-arm", native_files=[path]`.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement** a modal `prism.popup`: name (`text_field`, default `build-<buildtype>`), buildtype (`prism.choice(["debug", "debugoptimized", "release", "plain"])`), native files and cross files (each a `list_field` with "Add…" calling `prism.choose_files(kind="open_many", filters=[("Machine files", "*.ini *.txt")])`, and "New from template" calling `meson.machine_template(name)` then opening the file in the editor), extra options (`text_field`, space-separated `name=value`), "Set up" and "Cancel". Set up runs on `self._runner`, closes the popup, result in the status bar.
- [ ] **Step 4: Run; expect PASS;** whole suite passes.
- [ ] **Step 5: Commit** `feat(app): a popup to set up a build folder with machine files`.

---

## After the tasks

Run Candide on the PRISM checkout on Coder under Xvfb (`dock_shot.py` pattern): press Ctrl+B in `builddir`, screenshot the Build panel; break one line in a `.cpp`, build, check Problems and the marks. Update `docs/superpowers/specs/...` only if a decision changed. Bump Candide's version when releasing (user's consent to push).
