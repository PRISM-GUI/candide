# New Project from templates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** File > New Project… in Candide creates a project from PRISM's shipped templates (C++ app,
Python app) or any online Copier template, through a form built from the template's questions.

**Architecture:** PRISM holds both templates in one Copier repository (a `kind` question picks
`templates/{{ kind }}`) and ships a copy in the `prism-gui` wheel. Candide reads `copier.yml` into a
form model (pure, sandboxed Jinja), calls Copier's public `run_copy` with the changed answers, asks
before running an untrusted template's commands, then opens the project in a new window.

**Tech Stack:** Copier ≥ 9, Jinja2 sandbox, PyYAML (Copier deps); PRISM Python binding (`vb.form`,
`text_field`, `checkbox`, `choice`, popups); Meson (wheel package data); pytest, doctest.

**Spec:** /home/jeandet/Documents/prog/candide/docs/superpowers/specs/2026-12-08-project-templates-design.md

## Global Constraints

- Repos: PRISM /home/jeandet/Documents/prog/PRSIM, Candide /home/jeandet/Documents/prog/candide, both on `main` (user rule: no feature branches).
- Template kinds: `cpp_app` (C++ app, default) and `python_app` (Python app); `_subdirectory: templates/{{ kind }}`; `templates/app` moves to `templates/cpp_app`.
- Hidden question `prism_ref` (`when: false`, default `{{ _copier_conf.vcs_ref_hash or 'main' }}`) pins PRISM in the generated project; Candide passes `prism_ref=v<prism-gui version>` for the wheel's copy.
- Version: `importlib.metadata.version("prism-gui")`; release tags are `v<version>` (e.g. `v0.1.9`).
- Wheel-copy projects record `_src_path: gh:PRISM-GUI/PRISM` and `_commit: v<version>` in `.copier-answers.yml`.
- The form's Jinja runs in `jinja2.sandbox.SandboxedEnvironment`, no extensions; anything failing to render is not passed to Copier.
- Copier is called first without `unsafe`; on its unsafe-template error Candide asks "This template runs commands on your computer when it generates a project. Trust <URL> and continue?" (Trust / Cancel); only then `unsafe=True`.
- Templates list + trust: `user_settings()/templates.json` via `core/files.write_atomic` / `read_json`; never in a project's `.candide`.
- First commit message: `Start from the <template title> template`; skipped with a status note when git is missing.
- Destination must not exist or be empty. New window: `sys.executable -m candide <folder>`, environment inherited, folder trusted (core/trust.py) before launch.
- Candide adds dependency `copier>=9`; raises `prism-gui` floor to the PRISM release carrying the templates (after Task 3 ships).
- Builds and tests run on the laptop container (pc-p-jeandet, podman `prism-build`), ONE command at a time, in the foreground (Bash timeout 600000 ms); never backgrounded; check `pgrep -a ninja` when unsure. rsync never with `--delete`.
- Commits: explicit pathspecs, never `-a` / `add -A` / checkout / stash / reset; end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never push. Untracked `uv.lock` files are not ours.
- Before the end of each PRISM task touching .cpp: `-O3 -Werror` compile of the touched .cpp (none expected here).

Container commands (used by every task):
- PRISM sync: from PRISM dir `rsync -a --exclude 'builddir*/' --exclude .venv/ --exclude .cvenv/ --exclude .git/ --exclude .superpowers/ --exclude __pycache__ ./ pc-p-jeandet:prism-box/PRSIM/`
- PRISM build + C++: `ssh pc-p-jeandet 'podman exec -w /home/coder/PRSIM prism-build bash -lc "ninja -C builddir && meson test -C builddir --print-errorlogs 2>&1 | tail -15"' 2>&1 | grep -v squashfs`
- PRISM Python: `ssh pc-p-jeandet 'podman exec -w /home/coder/PRSIM prism-build bash -lc "PYTHONPATH=builddir/python python3 -m pytest -q python/tests 2>&1 | tail -8"' 2>&1 | grep -v squashfs`
- prism-cli: `ssh pc-p-jeandet 'podman exec -w /home/coder/PRSIM/tools/prism-cli prism-build bash -lc "python3 -m pytest -q tests 2>&1 | tail -8"' 2>&1 | grep -v squashfs` (install `copier>=9` in the container's user site if missing)
- Candide sync: from candide dir, same rsync to `pc-p-jeandet:prism-box/candide/`
- Candide: `ssh pc-p-jeandet 'podman exec -w /home/coder/candide prism-build bash -lc "PYTHONPATH=~/PRSIM/builddir/python:src .cvenv/bin/python -m pytest -q -p no:cacheprovider tests 2>&1 | tail -8"' 2>&1 | grep -v squashfs` (add `copier>=9` to `.cvenv` with `uv pip install`)

## Review Focus

1. A destination path with `~`, spaces or a trailing slash: expanded and normalized, never a folder literally named `~` (Task 6 test).
2. A template URL that fails to clone (offline, typo, private repo): a plain error in the form, nothing written, no half folder left (Task 6 test).
3. A `copier.yml` with a question whose `default` references a later question or uses an unknown filter: the field stays empty and the form still opens (Task 5 test).
4. Two quick New Project runs into the same destination: the second is refused as non-empty (Task 6 test).
5. Generation that fails half-way (Copier error after writing some files): the destination is removed if Candide created it (Task 6 test).

---

### Task 1: PRISM — one Copier repository, two kinds (C++ part)

**Files:**
- Modify: `copier.yml` (add `kind` first, `_subdirectory: templates/{{ kind }}`, `prism_ref`, `when` on C++-only questions: `targets`, `reflection`, and `project_class` stays `when: false`)
- Move: `templates/app/` → `templates/cpp_app/` (git mv)
- Modify: `templates/cpp_app/subprojects/prism.wrap.jinja` (`revision = {{ prism_ref }}`)
- Modify: `.github/workflows/ci.yml` (template job: paths, `--data kind=cpp_app`), `tools/prism-cli/README.md`, `tools/prism-cli/src/prism_cli/project.py` (answers include `kind: cpp_app`), `tools/prism-cli/tests/test_project.py:211` path
- Test: `tools/prism-cli/tests/test_template.py`

**Interfaces:**
- Produces: the root `copier.yml` contract: `kind ∈ {cpp_app, python_app}`, `prism_ref: str` (hidden), shared questions `project_name`, `project_slug`, `description`, `author`, `license`, `github_ci`.

- [ ] **Step 1: Write the failing tests** in `test_template.py` (render with `copier.run_copy(str(repo_root), dest, data=..., defaults=True, vcs_ref="HEAD")` as the existing tests do):
  - `test_cpp_app_renders_from_kind`: `data={"kind": "cpp_app", "project_name": "Demo"}` → `dest/"meson.build"` and `dest/"src/main.cpp"` exist.
  - `test_prism_ref_pins_the_wrap`: `data={"kind": "cpp_app", "prism_ref": "v0.1.9"}` → `"revision = v0.1.9"` in `subprojects/prism.wrap`.
  - `test_cpp_questions_hidden_for_python`: load `copier.yml` with PyYAML; `targets` and `reflection` have a `when` mentioning `cpp_app`.
- [ ] **Step 2: Run prism-cli tests** — Expected: the three new tests FAIL (no `kind`, wrap pins hash/main).
- [ ] **Step 3: Implement** the `copier.yml` changes, the move, the wrap line, prism-cli answers, CI and README paths.
- [ ] **Step 4: Run prism-cli tests** — Expected: all PASS (existing ones too).
- [ ] **Step 5: Commit** `feat(template): one Copier repository with a kind question; templates/app becomes templates/cpp_app; prism_ref pins the wrap`

### Task 2: PRISM — the Python app template

**Files:**
- Create: `templates/python_app/` — `pyproject.toml.jinja`, `src/{{ project_slug }}/__init__.py.jinja`, `src/{{ project_slug }}/app.py.jinja`, `tests/test_app.py.jinja`, `README.md.jinja`, `.gitignore`, `{% if license == 'MIT' %}LICENSE{% endif %}.jinja`, `{% if github_ci %}.github{% endif %}/workflows/ci.yml.jinja`, `{{ _copier_conf.answers_file }}.jinja` (same as cpp_app's)
- Modify: `.github/workflows/ci.yml` (template job also renders `kind=python_app`, `pip install -e .[test]` against the just-built PRISM wheel or `PYTHONPATH`, runs its pytest and `python -m <slug>.app` headless)
- Test: `tools/prism-cli/tests/test_template.py`

**Interfaces:**
- Consumes: Task 1's `kind`, `prism_ref`.
- Produces: a Python project whose `pyproject.toml` depends on `prism-gui>={{ prism_ref[1:] }}` when `prism_ref` starts with `v`, else `prism-gui`; script `{{ project_slug }} = "{{ project_slug }}.app:main"`; `app.py` defines a `prism.Model` subclass (style of PRISM `python/examples/01_counter.py`) and `main()` calling `prism.run`.

- [ ] **Step 1: Write the failing tests**:
  - `test_python_app_renders`: `data={"kind": "python_app", "project_name": "My Tool", "prism_ref": "v0.1.9"}` → files `pyproject.toml`, `src/my_tool/app.py`, `tests/test_app.py` exist; no `meson.build`; `'prism-gui>=0.1.9'` in pyproject.
  - `test_python_app_without_tag_depends_on_any_prism`: `prism_ref="main"` → `'"prism-gui"'` in pyproject and no `>=`.
  - `test_python_app_test_passes` (marked to skip when `prism` is not importable): run the rendered project's pytest with `PYTHONPATH=<rendered>/src` in a subprocess → returncode 0.
- [ ] **Step 2: Run prism-cli tests** — Expected: new tests FAIL (no such subdirectory).
- [ ] **Step 3: Implement** the template (the model: as small as the C++ template's `model.hpp`; its test checks the model's logic without a window).
- [ ] **Step 4: Run prism-cli tests** (with `PYTHONPATH=~/PRSIM/builddir/python` so the third test runs) — Expected: PASS.
- [ ] **Step 5: Commit** `feat(template): a PRISM Python app template (kind=python_app)`

### Task 3: PRISM — templates in the wheel, `prism.project_template_dir()`

**Files:**
- Modify: `python/prism/meson.build` (install `copier.yml` and `templates/` under `prism/project_templates/`; mirror into `builddir/python/prism/project_templates` so `PYTHONPATH=builddir/python` works, as `__init__.py` is copied today)
- Modify: `python/prism/__init__.py` (`def project_template_dir() -> pathlib.Path`)
- Modify: `doc/` page for project tooling (`prism new`): mention the two kinds and the shipped copy
- Test: `python/tests/test_project_templates.py`

**Interfaces:**
- Produces: `prism.project_template_dir() -> pathlib.Path` — a folder holding `copier.yml` and `templates/cpp_app`, `templates/python_app`, Jinja file names intact. Raises `FileNotFoundError` with a clear message if absent.

- [ ] **Step 1: Write the failing tests**:
  - `test_template_dir_holds_both_kinds`: `(d/"copier.yml").is_file()`, `(d/"templates/cpp_app").is_dir()`, `(d/"templates/python_app").is_dir()`.
  - `test_jinja_names_survive`: some file under `templates/cpp_app` has `{{` or `{%` in its name.
  - `test_renders_offline` (skip if `copier` missing): `copier.run_copy(str(d), tmp, data={"kind": "python_app", "project_name": "X"}, defaults=True)` → `tmp/"pyproject.toml"` exists.
- [ ] **Step 2: Rebuild PRISM, run PRISM Python** — Expected: FAIL (`project_template_dir` missing).
- [ ] **Step 3: Implement** (Meson `install_subdir`/`install_data` with `preserve_path`; check the names survive — if Meson mangles them, copy with a small custom_target and say so).
- [ ] **Step 4: Rebuild, run PRISM Python and the full C++ suite** — Expected: PASS; `sphinx-build -W doc <out>` clean.
- [ ] **Step 5: Commit** `feat(python): the wheel ships PRISM's project templates; prism.project_template_dir()`

### Task 4: Candide — the templates registry

**Files:**
- Create: `src/candide/core/templates.py`
- Modify: `pyproject.toml` (`copier>=9`)
- Test: `tests/core/test_templates.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Template: title: str; source: str; preset: dict[str, object]; shipped: bool; trusted: bool`
  - `shipped_templates() -> list[Template]` — `PRISM C++ app` / `PRISM Python app`, `source=str(prism.project_template_dir())`, `preset={"kind": "cpp_app"|"python_app"}`, `shipped=True`, `trusted=True`; empty list (no error) when `project_template_dir` is missing (older prism-gui).
  - `class TemplateStore(path: Path)`: `recent() -> list[Template]` (most recent first), `remember(source: str) -> None` (moves to front, no duplicates), `trust(source: str) -> None`, `is_trusted(source: str) -> bool`; file `user_settings()/templates.json` via `write_atomic`/`read_json`.
  - `all_templates(store) -> list[Template]` — shipped first, then recent.

- [ ] **Step 1: Write the failing tests**: shipped order and presets (monkeypatch `prism.project_template_dir`); missing function → `[]`; `remember` twice keeps one entry at the front; `trust` persists across a new `TemplateStore` on the same path; a corrupt `templates.json` reads as empty.
- [ ] **Step 2: Run Candide tests** — Expected: FAIL (module missing).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run Candide tests** — Expected: PASS.
- [ ] **Step 5: Commit** `feat(templates): the templates registry: shipped PRISM templates, remembered online ones, trust`

### Task 5: Candide — `copier.yml` to a form model (pure, sandboxed)

**Files:**
- Create: `src/candide/core/copier_form.py`
- Test: `tests/core/test_copier_form.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Question: name: str; label: str; kind: Literal["text", "bool", "choice", "multi", "secret"]; choices: tuple[tuple[str, object], ...]; default: object; when: str | bool; validator: str | None`
  - `load_questions(copier_yml: Path, preset: dict) -> list[Question] | None` — `None` when the file does not load as plain YAML (e.g. `!include`); keys starting with `_` skipped; preset names and `when: false` constants skipped; unknown `type` or dict/list defaults skipped.
  - `render(text_or_value, answers: dict) -> object | None` — `SandboxedEnvironment`, no extensions; `None` on any error.
  - `visible(q, answers) -> bool`, `default_of(q, answers) -> object | None`, `error_of(q, answers) -> str` (rendered validator, stripped; `""` when fine or unrenderable).
  - `changed_answers(questions, answers, defaults_seen) -> dict` — only values the user changed from the default the form showed, plus the preset.

Mapping (spec table): `str`/`int`/`float`/`path` → text; `bool` → bool; `choices` → choice, with `multiselect: true` → multi; `secret: true` → secret; `help` → label, else the name.

- [ ] **Step 1: Write the failing tests** — one per mapping row; PRISM's own root `copier.yml` (via `prism.project_template_dir()`) with preset `kind=python_app` hides `targets`; `default_of(project_slug, {"project_name": "My App"}) == "my_app"`; a default using `{{ x | nosuchfilter }}` gives `None`; a sandbox escape attempt `{{ ''.__class__.__mro__ }}`-style attribute access gives `None`, not a value; `!include` file → `None`; `changed_answers` drops untouched fields and keeps the preset.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat(templates): copier.yml questions as a form model, rendered in a Jinja sandbox`

### Task 6: Candide — generate a project

**Files:**
- Create: `src/candide/core/new_project.py`
- Test: `tests/core/test_new_project.py`

**Interfaces:**
- Consumes: `Template` (Task 4), `changed_answers` output (Task 5).
- Produces:
  - `class NeedsTrust(Exception)`, `class NewProjectError(Exception)` (message shown to the user).
  - `destination(text: str) -> Path` — expands `~`, normalizes, absolute.
  - `generate(template: Template, dest: Path, answers: dict, *, unsafe: bool = False, copy=copier.run_copy, run=subprocess.run, version: str | None = None) -> Path` — refuses non-empty `dest`; calls `copy(template.source, str(dest), data=answers | template.preset | ({"prism_ref": f"v{version}"} if template.shipped else {}), defaults=True, unsafe=unsafe)`; Copier's unsafe error → `NeedsTrust`; any other Copier/git error → `NewProjectError` and `dest` removed if it did not exist before; for shipped templates, `rewrite_answers(dest, version)`; then git init/add/commit `Start from the <title> template` (git missing → no error, returns normally; caller reports).
  - `rewrite_answers(dest: Path, version: str) -> None` — sets `_src_path: gh:PRISM-GUI/PRISM`, `_commit: v<version>` in `.copier-answers.yml`, other lines kept.

- [ ] **Step 1: Write the failing tests** (Review Focus 1, 2, 4, 5 included):
  - `destination("~/x y/")` == `Path.home()/"x y"`.
  - non-empty dest → `NewProjectError`, nothing written.
  - fake `copy` raising `copier.errors.UnsafeTemplateError` → `NeedsTrust`; with `unsafe=True` the fake receives `unsafe=True`.
  - fake `copy` that writes a file then raises → `NewProjectError`, `dest` gone.
  - fake `copy` raising on a bad URL (simulate the clone error type) → `NewProjectError` with the URL in its message, no folder.
  - `rewrite_answers` on a sample file → the two keys replaced, a custom answer kept.
  - real Copier, shipped Python app (`prism.project_template_dir()`, `version="0.1.9"`) into tmp: `pyproject.toml` has `prism-gui>=0.1.9`; answers file has `gh:PRISM-GUI/PRISM` and `v0.1.9`; `git log --oneline` shows one commit `Start from the PRISM Python app template` (repo init with `-b main`, user name/email set via `-c` so it runs on a bare CI box).
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat(templates): generate a project: Copier, trust on demand, answers file, first commit`

### Task 7: The form in a popup — check, and the PRISM piece if needed

**Files:**
- Test: `tests/ui/test_new_project_form.py` (Candide)
- Possibly modify (PRISM): `python/src/py_view.hpp` / `python/src/prism_ext.cpp`, `python/tests/` — only if the check fails

**Interfaces:**
- Produces: a known way to show a form whose field list is chosen when the popup opens (a different list per template), with per-field visibility (`visible=` flags) and live defaults.

- [ ] **Step 1: Write the failing test**: a headless Candide-style `prism.Model` with a popup whose content builds `len(fields)` text fields from a list set before opening; open with 2 fields, close, open with 3 → the third field exists (find it as the binding's tests find widgets, e.g. by `prism._click`/accessibility helpers already used in `tests/ui`).
- [ ] **Step 2: Run** — if it PASSES with no change, record "popup content is rebuilt per open" in the report and skip to Step 5 (commit the test only).
- [ ] **Step 3 (only if it failed): the smallest PRISM addition** that rebuilds a popup's content on open (or a `vb.section` keyed by a field), with a PRISM Python test first (red → green), full PRISM suites.
- [ ] **Step 4: Run** both suites — Expected: PASS.
- [ ] **Step 5: Commit** (per repo) `test(templates): a popup form rebuilt per template` / PRISM `feat(python): …` if Step 3 ran

### Task 8: Candide — the New Project window flow

**Files:**
- Create: `src/candide/ui/new_project.py` (`NewProjectSide`, held by the window as `self._new_project`, like `GitSide`)
- Modify: `src/candide/app.py` (File menu item `New Project…`, Start panel button `New Project…`, popups, command `project.new`)
- Test: `tests/ui/test_new_project.py`, `tests/test_app.py` (menu/command)

**Interfaces:**
- Consumes: Tasks 4-7.
- Produces: command `project.new(template: str, destination: str, answers: dict | None = None)` (template = title or source; runs without UI; returns the folder path; raises `NeedsTrust` text as an error result for an untrusted template's commands — agents cannot grant trust); `NewProjectSide.launch(folder)` = `subprocess.Popen([sys.executable, "-m", "candide", str(folder)])` after `Trust.trust(folder)`.

Flow: template list popup (shipped, recent, "Other template…" with a source field) → form popup (`vb.form`: one field per visible `Question`, `Destination folder` first, default `<last parent or home>/<slug or name>`; error text under a field from `error_of`; Create button disabled while any error) → generate on a worker (`core.post` back; "Generating…" status) → on `NeedsTrust` the trust popup with the spec's exact text → on success `remember(source)` for non-shipped, `launch`, status "Opened <folder> in a new window"; if it has `meson.build`, the new window's Build menu offers setup as today (no extra code). The last parent folder is remembered in `templates.json` (`last_parent`).

- [ ] **Step 1: Write the failing tests**: menu has `New Project…`; Start panel has the button; choosing the shipped Python app and Create with a tmp destination calls a faked `launch` with that folder, and the folder holds `pyproject.toml`; untrusted fake template raising unsafe → trust popup shown with the exact text; Cancel → nothing generated; Trust → generated and `is_trusted` true; `project.new` command generates without UI; an online source is remembered and listed first among recent next time.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full Candide suite** — Expected: PASS.
- [ ] **Step 5: Look at it** (AGENTS.md rule; Candide memory "SEE IT" recipe on the container: Xvfb + python-xlib + Pillow): screenshot the template list, the form, and the generated Python app running; fix what looks wrong.
- [ ] **Step 6: Commit** `feat(templates): File > New Project… and the Start panel's button: template list, form, trust, new window`

### Task 9: Docs and floor

**Files:**
- Modify: Candide `README.md` (New Project section), `docs/backlog.md` (mark the entry done, keep "Update from Template" and the Meson/Python-package templates as left), `pyproject.toml` (`prism-gui>=` the release carrying Task 3 — set when that release exists; until then leave a `# raise to the release with project_template_dir` note in the report, not the file)
- Modify: PRISM `doc/` (already done in Task 3; check)

- [ ] **Step 1:** Update the docs; `sphinx-build -W doc <out>` in PRISM clean.
- [ ] **Step 2:** Full suites once: PRISM C++, PRISM Python, prism-cli, Candide — record real counts.
- [ ] **Step 3: Commit** `docs: New Project from templates`
