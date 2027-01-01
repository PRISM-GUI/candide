"""New Project, of a project's window and of the start window: choose a template, answer its questions, generate on a
worker, open the new folder. The question fields are made per template, because their number and kinds depend on it."""

from __future__ import annotations

import concurrent.futures
import importlib.metadata
import os
import pathlib
import subprocess
from collections.abc import Callable

import prism

from candide.core.copier_form import (
    Question,
    changed_answers,
    default_of,
    error_of,
    load_questions,
    questions_file,
    suggested,
    visible,
)
from candide.core.launch import candide_command
from candide.core.new_project import (
    NeedsTrust,
    NewProjectError,
    destination as destination_of,
    fetch_questions,
    folder_name,
    generate,
    local_folder,
    taken,
    user_name,
)
from candide.core.recent import RecentFolders
from candide.core.templates import Template, TemplateStore, all_templates
from candide.core.project_update import made_from, needs_trust
from candide.core.trust import Trust

CANNOT_SHOW = "Candide cannot show this template's questions: it will use their defaults"
OTHER_PLACEHOLDER = "Other: URL, gh:owner/repo, folder"
_FIRST_TYPED = ("project_name", "name", "project_slug")
_NAME_QUESTIONS = ("project_slug", "project_name", "name")


def update_question(source: str) -> str:
    return f"This project was made from {source}. Updating runs what that template says on your computer. Trust it and continue?"


def trust_question(source: str) -> str:
    return f"This template runs commands on your computer when it generates a project. Trust {source} and continue?"


def _version() -> str | None:
    try:
        return importlib.metadata.version("prism-gui")
    except importlib.metadata.PackageNotFoundError:
        return None


def _start_folder(store: TemplateStore, recent: RecentFolders) -> pathlib.Path:
    parent = store.last_parent()
    return parent if parent is not None and parent.is_absolute() and parent.is_dir() else recent.usual_parent()


def _truthy(value: object) -> bool:
    return str(value).strip().lower() not in ("", "false", "0", "no", "none")


def _initial(q: Question, answers: dict, live: bool, author: str | None = None) -> object:
    """What the form shows for `q` before the user touches it; without an `author`, the template's own default."""
    default = default_of(q, answers, live)
    if author is not None:
        default = suggested(q, default, author)
    if q.kind == "bool":
        return _truthy(default)
    if q.kind == "multi":
        return list(default) if isinstance(default, list) else []
    if q.kind == "choice":
        values = [value for _label, value in q.choices]
        return next((v for v in values if str(v) == str(default)), values[0] if values else "")
    return "" if default is None else str(default)


class Field:
    """One question's handles: a value for most kinds, a checkbox per choice for a multi."""

    def __init__(self, side, q: Question, prefix: str):
        w = side.w
        name = f"np_{prefix}_{q.name}"
        self.flag = w.new_field(prism.checkbox(True), f"{name}_shown")
        self.error = w.new_field(prism.label("", wrap=True), f"{name}_error")
        self.has_error = w.new_field(prism.checkbox(False), f"{name}_has_error")
        if q.kind == "multi":
            self.boxes = [w.new_field(prism.checkbox(False), f"{name}_{i}") for i, _ in enumerate(q.choices)]
            self.handle = None
        elif q.kind == "bool":
            self.handle = w.new_field(prism.checkbox(False), name)
        elif q.kind == "choice":
            labels = [label for label, _value in q.choices]
            self.handle = w.new_field(prism.choice(labels, labels[0] if labels else None), name)
        else:
            self.handle = w.new_field(prism.text_field("", password=q.kind == "secret"), name)
            self.handle.on_submit(lambda _text: side.create())
        for handle in [*getattr(self, "boxes", []), *([self.handle] if self.handle is not None else [])]:
            handle.observe(lambda _value: side.refresh())
        self.q = q

    def value(self) -> object:
        q = self.q
        if q.kind == "multi":
            return [value for box, (_label, value) in zip(self.boxes, q.choices) if box.value]
        if q.kind == "choice":
            return dict(q.choices).get(self.handle.value, "")
        return self.handle.value

    def show(self, value: object) -> None:
        q = self.q
        if q.kind == "multi":
            for box, (_label, v) in zip(self.boxes, q.choices):
                box.value = v in value
        elif q.kind == "choice":
            self.handle.value = next((label for label, v in q.choices if v == value), None)
        else:
            self.handle.value = value


class NewProjectFields(prism.Model):
    """Of a window that has New Project."""

    np_list_popup = prism.popup(modal=True, width=520)
    np_list_title = prism.label("New Project", heading=True)
    np_list = prism.list_field([])
    np_source = prism.text_field("", placeholder=OTHER_PLACEHOLDER)
    np_next = prism.button("Next")
    np_form_popup = prism.popup(modal=True, width=560)
    np_form_title = prism.label("", heading=True)
    np_notice = prism.label("")
    np_dest = prism.text_field("", placeholder="Destination folder")
    np_browse = prism.button("Choose Folder…", primary=False)
    np_message = prism.label("", wrap=True)
    np_ok = prism.field(True)
    np_idle = prism.field(True)
    np_list_message = prism.label("", wrap=True)
    np_list_has_message = prism.field(False)
    np_create = prism.button("Create")
    np_cancel = prism.button("Cancel", primary=False)
    np_trust_popup = prism.popup(modal=True, width=480)
    np_trust_text = prism.label(trust_question("this template"), wrap=True)
    np_trust_yes = prism.button("Trust")
    np_trust_no = prism.button("Cancel", primary=False)


def _open_window(folder: pathlib.Path, note: str = "") -> None:
    subprocess.Popen(candide_command(folder, *(["--note", note] if note else [])))


class NewProjectSide:
    """Held by the window, `w`, a NewProjectFields. `post` runs a call on its logic thread, `status` is the label that says how
    it goes once the form is closed, `open_folder` shows the project made."""

    def __init__(
        self,
        window,
        post: Callable,
        status,
        store: TemplateStore | None = None,
        open_folder: Callable[[pathlib.Path], None] = _open_window,
        choose_files: Callable | None = None,
        recent: RecentFolders | None = None,
    ):
        self.w, self._status, self._open_folder = window, status, open_folder
        self._stopped = False
        self._post = lambda act: post(lambda: None if self._stopped else act())  # an answer after the end changes nothing
        self._choose_files = choose_files or prism.choose_files
        self._recent = recent or RecentFolders()
        self._parent = pathlib.Path()  # the folder the form proposes to make it in
        self._making: concurrent.futures.Future | None = None
        self.store = store or TemplateStore()
        self._worker = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="candide-new-project")
        self._templates: list[Template] = []
        self._template: Template | None = None
        self._fields: list[Field] = []
        self._seen: dict[str, object] = {}  # what the form proposed
        self._author = ""
        self._dest_seen = ""
        self._taken = ""  # why the folder chosen cannot be used, as it is shown
        self._cache: dict[tuple, list[Field]] = {}
        self._busy = False
        self._token = 0  # which form a result belongs to: a newer form makes older results stale
        self._refreshing = False
        self._listing = False
        self._when_trusted = lambda: None  # what waits for the trust question's yes
        window.np_list.observe_selected(self._row_selected)
        window.np_next.observe(lambda _clicks: self._other())
        window.np_create.observe(lambda _clicks: self.create())
        window.np_source.on_submit(lambda _text: self._other())
        window.np_browse.observe(lambda _clicks: self._ask_parent())
        window.np_dest.observe(lambda _text: self._look_at_destination())
        window.np_dest.on_submit(lambda _text: self.create())
        window.np_cancel.observe(lambda _clicks: setattr(window.np_form_popup, "open", False))
        window.np_trust_yes.observe(lambda _clicks: self._trusted())
        window.np_trust_no.observe(lambda _clicks: setattr(window.np_trust_popup, "open", False))

    def stop(self) -> None:
        """Waits only for a project being made, which would be left half done; nothing opens it then, so it is among the
        recent folders."""
        making, self._stopped = self._making, True
        self._worker.shutdown(wait=False, cancel_futures=True)
        if making is None or making.cancelled():
            return
        if making.exception() is None:
            self._recent.add(making.result().folder)

    def launch(self, folder: pathlib.Path, *, trust: bool = False, note: str = "") -> None:
        """Trusted only when the template was: a template the user never trusted could have put
        files there that Candide runs once the folder is trusted; the new window asks instead.
        `note`: what it says in its status bar, once it opens."""
        if trust:
            Trust().trust(folder)
        self._open_folder(folder, note)

    def command(self, template: str, destination: str, answers: dict | None = None) -> str:
        """Makes a project from a template (its title or source) in a folder, with these answers
        (the questions' names); returns the folder. A template not trusted yet is refused: only
        the user grants trust, in File > New Project…."""
        chosen = self._find(template)
        try:
            made = generate(chosen, destination_of(destination), answers or {}, unsafe=self._trusts(chosen),
                            version=_version())
        except NeedsTrust as error:
            raise NewProjectError(f"{error} is not trusted: make a project from it in File > New Project… once") from error
        return str(made.folder)

    def _find(self, text: str) -> Template:
        known = {t.title: t for t in all_templates(self.store)} | {t.source: t for t in all_templates(self.store)}
        return known.get(text) or Template(text, text, {}, False, self.store.is_trusted(text))

    def _trusts(self, template: Template) -> bool:
        return template.shipped or self.store.is_trusted(template.source)

    def _live(self) -> bool:
        return self._template is not None and self._trusts(self._template)

    def build(self, vb) -> None:
        vb.popup(self.w.np_list_popup, self.build_list)
        vb.popup(self.w.np_form_popup, self.build_form)
        vb.popup(self.w.np_trust_popup, self.build_trust)

    def build_list(self, vb) -> None:
        w = self.w
        vb.vstack(lambda: (
            vb.widget(w.np_list_title),
            vb.visible_if(w.np_list_has_message, lambda: vb.widget(w.np_list_message)),
            vb.list(w.np_list, selectable=True),
            vb.hstack(lambda: (vb.widget(w.np_source), vb.widget(w.np_next))),
        ))

    def build_form(self, vb) -> None:
        w = self.w
        vb.vstack(lambda: (
            vb.widget(w.np_form_title),
            vb.widget(w.np_notice),
            vb.form(lambda: (
                vb.form_row("Destination folder", w.np_dest),
                *(self._row(vb, field) for field in self._fields),
            )),
            vb.widget(w.np_message),
            vb.hstack(lambda: (
                vb.enabled_if(w.np_idle, lambda: vb.widget(w.np_browse)),
                vb.spacer(),
                vb.enabled_if(w.np_idle, lambda: vb.widget(w.np_cancel)),
                vb.enabled_if(w.np_ok, lambda: vb.widget(w.np_create)),
            )),
        ))

    def _row(self, vb, field: Field):
        q = field.q
        labelled = (lambda handle, label: vb.form_row(label, handle))
        shown = (
            (lambda: [labelled(box, f"{q.label}: {label}") for box, (label, _v) in zip(field.boxes, q.choices)])
            if q.kind == "multi" else (lambda: [labelled(field.handle, q.label)])
        )
        return vb.visible_if(field.flag, lambda: (
            *shown(), vb.visible_if(field.has_error, lambda: vb.form_row("", field.error)),
        ))

    def build_trust(self, vb) -> None:
        w = self.w
        vb.vstack(lambda: (
            vb.widget(w.np_trust_text),
            vb.hstack(lambda: (vb.spacer(), vb.widget(w.np_trust_no), vb.widget(w.np_trust_yes))),
        ))

    def _read_author(self) -> None:
        self._worker.submit(user_name).add_done_callback(
            lambda done: self._post(lambda: self._author_read(done.result())) if not done.cancelled() else None
        )

    def _author_read(self, name: str) -> None:
        self._author = name
        if self.w.np_form_popup.open:
            self.refresh()

    def show_list(self) -> None:
        self._read_author()
        self._templates = all_templates(self.store)
        self._listing = True
        self.w.np_list.replace_all([t.title for t in self._templates])
        self.w.np_list.selected = None
        self._listing = False
        self.w.np_source.value = ""
        self._list_message("")
        self._token += 1
        self.w.np_list_popup.open = True

    def _list_message(self, text: str) -> None:
        self.w.np_list_message.value = text
        self.w.np_list_has_message.value = bool(text)

    def _row_selected(self, index) -> None:
        if not self._listing and index is not None and index < len(self._templates):
            self.choose(self._templates[index])

    def _other(self) -> None:
        source = self.w.np_source.value.strip()
        if source:
            self.choose(self._find(os.path.expanduser(source) if source.startswith("~") else source))

    def choose(self, template: Template) -> None:
        self._token += 1
        folder = local_folder(template.source)
        if folder is not None and not self._made_from_a_release(template, folder):
            self._open_form(template, load_questions(questions_file(folder), template.preset))
            return
        token = self._token
        self._list_message("Reading the template…")
        future = self._worker.submit(fetch_questions, template.source, template.preset)
        future.add_done_callback(lambda done: self._post(lambda: self._fetched(done, template, token)))

    def _made_from_a_release(self, template: Template, folder: pathlib.Path) -> bool:
        """Copier takes the newest release of a repository on this disk too, except of one not trusted: `generate`
        gives it a copy of the folder as it is."""
        return not template.shipped and self._trusts(template) and (folder / ".git").exists()

    def _fetched(self, done, template: Template, token: int) -> None:
        if token != self._token:
            return
        try:
            questions = done.result()
        except NewProjectError as error:
            self._list_message(str(error))
        except Exception as error:
            self._list_message(f"Could not read {template.source}: {error}")
        else:
            self._open_form(template, questions)

    def _open_form(self, template: Template, questions: list[Question] | None) -> None:
        self.w.np_list_popup.open = False
        self._template = template
        self._fields = self._fields_of(template, questions or [])
        self.w.np_notice.value = "" if questions is not None else CANNOT_SHOW
        self.w.np_form_title.value = template.title
        self.w.np_message.value = ""
        self._busy = False
        self.w.np_idle.value = True
        self._reset()
        self.w.np_form_popup.open = True
        first = next((f for name in _FIRST_TYPED for f in self._fields if f.q.name == name and f.q.kind == "text"), None)
        if first is not None:
            first.handle.focus()

    def _fields_of(self, template: Template, questions: list[Question]) -> list[Field]:
        key = (template.source, repr(sorted(template.preset.items())), repr(questions))
        if key not in self._cache:
            prefix = f"t{len(self._cache)}"
            self._cache[key] = [Field(self, q, prefix) for q in questions]
        return self._cache[key]

    def _reset(self) -> None:
        self._refreshing = True
        self._seen = {}
        self._dest_seen = ""
        for field in self._fields:
            field.show(_initial(field.q, self._answers(), self._live(), self._author))
            self._seen[field.q.name] = field.value()
        self._refreshing = False
        self._read_start_folder()
        self.w.np_dest.value = self._default_destination()
        self.refresh()

    def _read_start_folder(self) -> None:
        """On the worker: which folder to make it in is read from folders on a disk that may not answer."""
        token, self._parent = self._token, pathlib.Path()
        self._worker.submit(_start_folder, self.store, self._recent).add_done_callback(
            lambda done: self._post(lambda: self._start_folder_read(token, done.result())) if not done.cancelled() else None
        )

    def _start_folder_read(self, token: int, parent: pathlib.Path) -> None:
        if token != self._token or self._parent != pathlib.Path():
            return  # another form, or another folder, was chosen meanwhile
        self._parent = parent
        self.refresh()  # the field follows, unless the user typed something meanwhile

    def _answers(self) -> dict:
        shown = {field.q.name: field.value() for field in self._fields}
        return {**shown, **(self._template.preset if self._template else {})}

    def _default_destination(self) -> str:
        answers = self._answers()
        name = next((str(answers[n]) for n in _NAME_QUESTIONS if answers.get(n)), "project")
        return str(self._parent / folder_name(name))

    def _ask_parent(self) -> None:
        self._choose_files(self._parent_picked, kind="folder", title="Make the project in")

    def _parent_picked(self, paths: list[str], error: str) -> None:
        if error:
            self.w.np_message.value = error
        elif paths:
            self._parent = pathlib.Path(paths[0])
            typed = self.w.np_dest.value
            own = "" if typed == self._dest_seen else pathlib.Path(typed.strip()).name
            self._dest_seen = self._default_destination()
            self.w.np_dest.value = str(self._parent / own) if own else self._dest_seen

    def refresh(self) -> None:
        """After any answer changes: show or hide questions, move the defaults the user has not
        overridden, show each validator's message."""
        if self._refreshing:
            return
        self._refreshing = True
        for field in self._fields:
            self._refresh_field(field)
        self._follow_destination()
        self._refreshing = False
        self.w.np_ok.value = not self._busy and not any(f.error.value for f in self._fields if f.flag.value)

    def _refresh_field(self, field: Field) -> None:
        q, answers = field.q, self._answers()
        live = self._live()
        field.flag.value = visible(q, answers, live)
        new = _initial(q, answers, live, self._author)
        if field.value() == self._seen.get(q.name):
            field.show(new)
        self._seen[q.name] = new
        field.error.value = error_of(q, self._answers(), live)
        field.has_error.value = bool(field.error.value)

    def _follow_destination(self) -> None:
        fresh = self._default_destination()
        if self.w.np_dest.value in ("", self._dest_seen):
            self.w.np_dest.value = fresh
        self._dest_seen = fresh

    def _look_at_destination(self) -> None:
        """On the worker: the folder may be on a slow disk."""
        text = self.w.np_dest.value
        try:
            dest = destination_of(text)
        except NewProjectError:  # said when the project is made: it may be half typed
            self._destination_seen(text, "")
            return
        self._worker.submit(taken, dest).add_done_callback(
            lambda done: self._post(lambda: self._destination_seen(text, done.result())) if not done.cancelled() else None
        )

    def _destination_seen(self, text: str, why: str) -> None:
        message = self.w.np_message
        if text != self.w.np_dest.value or self._busy:
            return
        if why or message.value == self._taken:  # never over what else is said there
            message.value = why
        self._taken = why

    def create(self) -> None:
        template, w = self._template, self.w
        if template is None or self._busy or not w.np_ok.value:
            return
        try:
            dest = destination_of(w.np_dest.value)
        except NewProjectError as error:
            w.np_message.value = str(error)
            return
        answers, live = self._answers(), self._live()
        shown = [f.q for f in self._fields if f.flag.value]
        own = {q.name: _initial(q, answers, live) for q in shown}  # Copier works these out again by itself
        answers = changed_answers(shown, answers, own, template.preset, live=live)
        self._generate(template, dest, answers, unsafe=self._trusts(template))

    def _generate(self, template: Template, dest: pathlib.Path, answers: dict, *, unsafe: bool) -> None:
        self._busy = True
        self.w.np_ok.value = False
        self.w.np_idle.value = False
        self.w.np_message.value = "Generating…"
        self._status.value = "Generating…"
        token = self._token
        future = self._worker.submit(generate, template, dest, answers, unsafe=unsafe, version=_version())
        self._making = future
        future.add_done_callback(
            lambda done: self._post(lambda: self._generated(done, template, dest, answers, token))
        )

    def _generated(self, done, template: Template, dest: pathlib.Path, answers: dict, token: int) -> None:
        w = self.w
        if self._making is done:
            self._making = None
        if token != self._token:
            self._finished_elsewhere(done, template)
            return
        self._busy = False
        w.np_idle.value = True
        try:
            made = done.result()
        except NeedsTrust:
            w.np_form_popup.open = False
            self.ask_trust(
                template.source, trust_question(template.source),
                lambda: self._generate(template, dest, answers, unsafe=True),
            )
            self._status.value = ""
        except Exception as error:
            w.np_message.value = str(error) if isinstance(error, NewProjectError) else f"Could not generate: {error}"
            self.refresh()
            w.np_form_popup.open = True  # closed by the trust question: the message lives in the form
            self._status.value = ""
        else:
            self._opened(template, made)

    def _finished_elsewhere(self, done, template: Template) -> None:
        """The user moved on to another form: the project is still made and opened, as asked, but
        a result for the old form touches none of the new one."""
        try:
            made = done.result()
        except NeedsTrust:
            self._status.value = f"{template.source} is not trusted: make a project from it in File > New Project… once"
        except Exception as error:
            self._status.value = str(error) if isinstance(error, NewProjectError) else f"Could not generate: {error}"
        else:
            self._launch(template, made)

    def _opened(self, template: Template, made) -> None:
        self.w.np_form_popup.open = False
        self._launch(template, made)

    def _launch(self, template: Template, made) -> None:
        self.store.set_last_parent(made.folder.parent)
        if not template.shipped:
            self.store.remember(template.source)
        try:
            self.launch(made.folder, trust=self._trusts(template), note=made.note)
        except OSError as error:
            self._status.value = f"Created {made.folder}, but could not open a window: {error}"
            return
        self._status.value = " ".join(
            part for part in (f"Opened {made.folder} in a new window", made.note) if part
        )

    def _trusted(self) -> None:
        self.w.np_trust_popup.open = False
        then, self._when_trusted = self._when_trusted, lambda: None
        then()

    def ask_trust(self, source: str, question: str, then) -> None:
        def trusted() -> None:
            self.store.trust(source)
            then()

        self._when_trusted = trusted
        self.w.np_trust_text.value = question
        self.w.np_trust_popup.open = True

    def update_project(self) -> None:
        """Brings the open project up to its template's newest release; asks first about a template never trusted."""
        made = made_from(self.w.core.workspace.root)
        if made is not None and needs_trust(made, self.store.is_trusted):
            self.ask_trust(made.source, update_question(made.source), self._update_project)
        else:
            self._update_project()

    def _update_project(self) -> None:
        self.w._run_command("project.update", worker=self.w._installer)
