# New Project from templates — design

Date: 2026-12-08. Repos: PRISM (the templates, shipped in the `prism-gui` wheel) and Candide (the
New Project flow). Backlog entry: candide docs/backlog.md, "Project templates with Copier".

## Why

Starting a project today means copying a folder by hand or running `prism new` in a terminal,
which downloads PRISM's template from GitHub. The user wants Candide to start new projects from
templates, with defaults shipped in the box and online templates supported too.

## Goals

1. **File > New Project…** (and a button on the Start panel) lists templates, shows the chosen
   template's questions as a form, generates the project, and opens it in a new Candide window.
2. **Shipped templates, offline**: a PRISM C++ app (exists today) and a PRISM Python app (new),
   both inside the `prism-gui` wheel Candide already depends on.
3. **Online templates**: any Copier template by Git URL or `gh:owner/repo`; the URLs used are
   remembered and listed next time.
4. **Safe with online templates**: a template's commands (Copier tasks, migrations, Jinja
   extensions) run only after the user trusts that template.
5. A command `project.new(template, destination, answers)` so agents can do it over MCP.

## Non-goals (for now)

- "Update from Template" (`copier update`). The projects are made so it can be added later (see
  *Answers file*), but it is not in this work.
- Templates for a plain Meson C/C++ program or library, and a plain Python package: later, in
  Candide ("for a start", the user).
- A template gallery or search. A folder picker (PRISM has none; the destination is typed).
- Switching the current window to another folder: a Candide window has one folder for life.

## Anti-goals

- An online template running code the user never agreed to.
- A form that disagrees with Copier: Copier stays the authority on answers and files.
- A second copy of PRISM's templates to keep in sync by hand.

## Approaches considered

A. **Candide reads `copier.yml` for the form; Copier's public `run_copy` generates** (chosen). The
   form covers Copier's common question types; Copier validates and renders.
B. Build the form from Copier's internal question objects: complete, but those are private (moved
   in Copier 9) and would break on a Copier update.
C. Run the `copier` CLI in a panel and answer its prompts: Candide's panels are not terminals, and
   it would feel like a shell, not a form.

Templates live in PRISM (PRISM's templates are PRISM's job), packaged into the wheel, so `prism
new` and Candide read one source. The user picked A with the templates in PRISM.

## PRISM: two templates, one Copier repository

Copier addresses a template by repository, not by subfolder. The documented way to keep several
templates in one repository is a templated `_subdirectory`. PRISM's root `copier.yml` becomes:

- a first question `kind` (choices: C++ app `cpp_app`, Python app `python_app`, default `cpp_app`),
- `_subdirectory: templates/{{ kind }}` (today's `templates/app` moves to `templates/cpp_app`),
- the current questions (`targets`, `reflection`, …) gated with `when: "{{ kind == 'cpp_app' }}"`;
  shared ones (`project_name`, `project_slug`, `description`, `author`, `license`, `github_ci`)
  stay for both.

`prism new` and its CI job keep working (they answer `kind=cpp_app`; the CLI's default source stays
`gh:PRISM-GUI/PRISM`).

**The Python app template** (`templates/python_app`): a project that runs with `uv run` / `pip
install -e .` and shows a PRISM window:

- `pyproject.toml` (hatchling; dependency `prism-gui>=<the version that generated it>`; a script
  entry `<slug> = "<slug>.app:main"`),
- `src/<slug>/__init__.py`, `src/<slug>/app.py` (a small model + `view` + `prism.run`, the same idea
  as the C++ template's model),
- `tests/test_app.py` (pytest, headless, checks the model's logic),
- `README.md`, `LICENSE` (MIT/none, as the C++ one), `.gitignore`, optional GitHub CI (runs pytest).
CI: PRISM's `template` job also renders and tests the Python app.

**In the wheel.** The `prism-gui` wheel installs `copier.yml` and `templates/` as package data (e.g.
`prism/project_templates/`), and `prism` exposes one function returning that folder (exact name left
to the builder, e.g. `prism.project_template_dir()`).

**Answers file.** A project generated from the wheel's copy records, in `.copier-answers.yml`,
`_src_path: gh:PRISM-GUI/PRISM` and `_commit: v<prism-gui version>` (the release tag), not the
site-packages path, so a later `copier update` fetches the right version from GitHub. Likewise the
C++ template's PRISM wrap pins the release tag, not `main`, when generated from the wheel (today it
uses `_copier_conf.vcs_ref_hash or 'main'`, and a non-git source has no hash).

## Candide: the New Project flow

**Entry points.** File > New Project… (no shortcut), a "New Project…" button on the Start panel,
the command `project.new` (palette and MCP).

**Step 1: choose a template.** A popup list (like quick open), in this order:
1. PRISM C++ app, PRISM Python app (shipped, from the wheel's copy),
2. online templates used before (most recent first, with their URL),
3. "Other template…": a field for a Git URL, `gh:owner/repo`, or a local folder.

**Step 2: answer the questions** in a form (`vb.form`), built from the template's `copier.yml`:

| Copier question | Form field |
|---|---|
| `type: str` / `int` / `float` / `path` | text field |
| `type: bool` | checkbox |
| `choices` | drop-down; `multiselect: true` → a checkbox per choice |
| `secret: true` | password field (never saved by Candide) |
| `help` | the field's label (the question name when no help) |
| `when` false | hidden |
| `when: false` (constant) | never shown (computed) |

Plus two fields of Candide's own on top: **Destination folder** (default: the parent folder used last,
else the home folder, joined with the slug or name) and nothing else. The shipped PRISM entries
preset `kind` and hide it.

Defaults and `when` are Jinja over the other answers; the form renders them with `jinja2` (a Copier
dependency) as the user types, so the slug follows the name. A default or condition the form cannot
render (an unknown filter or extension) leaves the field empty and the question is **not passed**:
Copier computes it. Answers the user did not change are not passed either: the form is a
convenience, Copier is the authority (`run_copy(..., data=<changed answers>, defaults=True)`). A
validator is rendered the same way to show its message under the field; Copier's own error on
generation is shown in the form too.

Questions the form cannot show (an unknown `type`, a `dict`/`yaml`/`json` default): not shown;
Copier uses the default.

**Step 3: generate** on a worker thread (Copier clones online templates with git and writes files),
the form showing progress and errors. The destination must not exist or be empty (as `prism new`).
Then, like `prism new`: `git init`, add, first commit "Start from the <template> template" (skipped
with a status note when git is missing).

**Step 4: open.** The new folder is marked trusted (core/trust.py: the user just made it) and a new
Candide window starts on it (a new process: `python -m candide <folder>`). If the project has a
`meson.build`, that window offers to set up the build folder through the existing Build menu flow
(no automatic build).

**Online templates and trust.** Copier refuses a template's tasks, migrations and Jinja extensions
unless called with `unsafe=True`. Candide calls Copier without it first; on Copier's "unsafe
template" error it asks: "This template runs commands on your computer when it generates a project.
Trust <URL> and continue?" Trust / Cancel. Trusting stores the URL in user settings (never in a
project's `.candide`, as folder trust). Shipped templates are trusted (they have no tasks today).
The remembered templates list and their trust live in `user_settings()/templates.json`, written with
`core/files.write_atomic`, read with `read_json`.

**Dependency.** Candide adds `copier>=9` (pure Python).

## Tests (TDD, both repos)

- PRISM: the root `copier.yml` renders both kinds (CI `template` job: C++ build as today; Python app
  installs and its pytest passes); `prism new` still renders the C++ app; the wheel holds the
  templates (a test reads `project_template_dir()`); the answers file of a wheel-copy render records
  `gh:PRISM-GUI/PRISM` and the version tag.
- Candide, pure parts first: `copier.yml` → form fields (each row of the table above; hidden `when`;
  unrenderable default left empty); changed-answers-only passed to Copier; destination rules
  (non-empty refused); remembered templates (order, no duplicates, trust flag); the unsafe-template
  path asks before calling Copier with `unsafe=True` (Copier faked to raise its unsafe error).
- Candide end to end: generate the shipped Python app into a temp folder with real Copier, check the
  files and the first commit; the new-window launch is faked.
- Look at it (AGENTS.md: passing tests are not enough): the New Project popup and form in a real
  Candide window, then the generated Python app running.

## Calls made after the builder check (the designer's, not the user's)

1. **Version and tag.** PRISM tags releases `v<version>` (`v0.1.9`). The version comes from
   `importlib.metadata.version("prism-gui")`; the tag written is `v` + it. A dev install carries the
   next release's version, whose tag exists once released: accepted.
2. **Where the source and tag are set.** A hidden question `prism_ref` (`when: false`, default
   `{{ _copier_conf.vcs_ref_hash or 'main' }}`) drives the C++ wrap pin; Candide passes
   `prism_ref=v<version>` when rendering the wheel's copy (`prism new` from GitHub keeps the hash).
   After `run_copy`, Candide rewrites `_src_path` and `_commit` in `.copier-answers.yml` (only for
   the wheel's copy): a small pure function, tested.
3. **Which `copier.yml` the form reads.** The root one, as Copier does; `_subdirectory`, `_exclude`,
   `_envops` are Copier's business. A template whose `copier.yml` uses `!include`, or fails to load
   as plain YAML: the form shows "Candide cannot show this template's questions: it will use their
   defaults", and generation proceeds with defaults. A third-party template has no `kind`; the
   hidden preset applies only to the two shipped entries.
4. **Jinja in the form runs in `jinja2.sandbox.SandboxedEnvironment`**, with no extensions: rendering
   an untrusted template's defaults must not run its code. Anything that fails there is "not passed"
   (Copier computes it after the trust step).
5. **Order and versions.** PRISM first (templates, wheel data, `project_template_dir`), released;
   Candide then raises its `prism-gui` floor to that release. Candide's tests run against the local
   PRISM build as today.
6. **The Python app** uses `prism.Model` with `prism.field` (as python/examples/01_counter.py); its
   test exercises the model without a window; the "does it run" check is `prism.run(...,
   headless_seconds=...)` in PRISM's CI job.
7. **The form in PRISM.** The pieces exist (`text_field(password=True)`, `checkbox`, `choice`,
   `vb.form`, `visible=` flags for `when`). The open point is a field list that differs per
   template: the first Candide task checks whether a popup's form can be built from a list chosen
   at open time; if not, the smallest PRISM piece that allows it is added (and released) first.
8. **New window.** `sys.executable -m candide <folder>`, inheriting the environment (so
   `CANDIDE_CONFIG_DIR` and the venv carry over); the folder is trusted in the parent before the
   launch. `core/trust.py`'s non-atomic write is left as is.

## Left to the builder

Exact names (`project_template_dir`, module names in Candide, the popup's look), how the wheel installs
the package data, the Python app's model (keep it as small as the C++ one), and how the form lays out
long help texts.
