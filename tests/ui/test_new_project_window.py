"""File > New Project…: the template list, the form, generation on a worker, the trust question
and the new window; Copier and the new process are real only where a test says so."""

import pathlib
import threading

import prism
import pytest

from candide.app import build_window
from candide.core import copier_form
from candide.core.copier_form import load_questions
from candide.core.core import open_workspace
from candide.core.recent import RecentFolders
from candide.core.new_project import Generated, NeedsTrust, NewProjectError
from candide.core.templates import Template, all_templates, own_templates, shipped_templates
from candide.ui import new_project as module
from candide.ui.new_project import trust_question

PYTHON = next(t for t in own_templates() if t.title == "Python package")
needs_templates = pytest.mark.skipif(not shipped_templates(), reason="this prism-gui ships no templates")


@pytest.fixture
def window(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    w = build_window(open_workspace(root))
    w._new_project.launched = []
    w._new_project.trusts = []
    w._new_project.notes = []

    def launch(folder, *, trust=False, note=""):
        w._new_project.launched.append(folder)
        w._new_project.trusts.append(trust)
        w._new_project.notes.append(note)

    w._new_project.launch = launch
    yield w
    w.close()


def _choose(app, window, template):
    """On the window's thread, as a click does."""
    chosen = threading.Event()
    window._post(lambda: (window._new_project.choose(template), chosen.set()))
    app.wait_until(chosen.is_set, 5)


def _create(app, window):
    window.np_create.value += 1
    app.wait_until(lambda: not window.np_form_popup.open or window.np_message.value not in ("", "Generating…"), 10)


def _fake_template(tmp_path, name="fake"):
    folder = tmp_path / name
    folder.mkdir(exist_ok=True)
    (folder / "copier.yml").write_text("project_name:\n  type: str\n  default: demo\n")
    return Template("Fake", str(folder), {}, False, False)


def test_the_file_menu_offers_new_project_and_opens_the_list(window):
    with prism.headless(window, timeout=10) as app:
        window._menu_chosen("New Project…")
        app.wait_until(lambda: window.np_list_popup.open, 5)
        assert window.np_list.to_list() == [t.title for t in [*own_templates(), *shipped_templates()]]


def test_the_start_tab_opens_the_list(window):
    with prism.headless(window, timeout=10) as app:
        lines = window._start.do.lines
        window._post(next(line for line in lines if line.text == "New Project").act)
        app.wait_until(lambda: window.np_list_popup.open, 5)


@needs_templates
def test_choosing_the_python_app_and_creating_launches_the_new_folder(window, tmp_path):
    python_app = next(t for t in shipped_templates() if t.title == "PRISM Python app")
    dest = tmp_path / "made" / "demo"
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, python_app)
        app.wait_until(lambda: window.np_form_popup.open, 5)
        window.np_dest.value = str(dest)
        _create(app, window)
        app.wait_until(lambda: window._new_project.launched, 30)
    assert window._new_project.launched == [dest]
    assert (dest / "pyproject.toml").exists()
    assert window.status.value.startswith(f"Opened {dest} in a new window")


def _open_python_form(app, window, author="Ada Lovelace"):
    window._post(lambda: (setattr(window._new_project, "_author", author), window._new_project.choose(PYTHON)))
    app.wait_until(lambda: window.np_form_popup.open, 5)
    return {field.q.name: field for field in window._new_project._fields}


def test_a_name_with_accents_makes_a_name_for_the_code_and_the_author_is_the_users(window, tmp_path):
    with prism.headless(window, timeout=10) as app:
        fields = _open_python_form(app, window)
        app.press_keys(["Ctrl+A"])
        app.type_text("Modèle d'été !")  # the keyboard is in the project's name at once
        app.wait_until(lambda: fields["project_slug"].handle.value == "modele_d_ete", 5)
        assert fields["author"].handle.value == "Ada Lovelace" and window.np_ok.value
        assert window.np_dest.value.endswith("modele_d_ete")
        window.np_dest.value = str(tmp_path / "out")
        _create(app, window)
        app.wait_until(lambda: window._new_project.launched, 30)
    assert (tmp_path / "out" / "src" / "modele_d_ete" / "__init__.py").exists()
    assert "Ada Lovelace" in (tmp_path / "out" / "LICENSE").read_text()


def test_the_authors_name_read_late_comes_into_the_open_form_unless_it_was_typed(window):
    with prism.headless(window, timeout=10) as app:
        fields = _open_python_form(app, window, author="")
        assert fields["author"].handle.value == "Your Name"
        window._post(lambda: window._new_project._author_read("Ada"))
        app.wait_until(lambda: fields["author"].handle.value == "Ada", 5)
        fields["author"].handle.value = "Grace"
        window._post(lambda: window._new_project._author_read("Eve"))
        window._post(lambda: setattr(window.status, "value", "done"))
        app.wait_until(lambda: window.status.value == "done", 5)
        assert fields["author"].handle.value == "Grace"


def test_the_default_destination_is_the_last_parent_or_home_with_the_name(window, tmp_path):
    window._new_project.store.set_last_parent(tmp_path)
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, _fake_template(tmp_path))
        app.wait_until(lambda: window.np_dest.value == str(tmp_path / "demo"), 10)


def test_the_folder_to_make_it_in_is_chosen_in_a_dialog_and_keeps_the_name(window, tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(window._new_project, "_choose_files", lambda done, **how: asked.append(done))
    (tmp_path / "elsewhere").mkdir()
    with prism.headless(window, timeout=10) as app:
        fields = _open_python_form(app, window)
        window.np_browse.value += 1
        app.wait_until(lambda: asked, 5)
        window._post(lambda: asked[0]([str(tmp_path / "elsewhere")], ""))
        app.wait_until(lambda: pathlib.Path(window.np_dest.value).parent == tmp_path / "elsewhere", 5)
        fields["project_name"].handle.value = "Lift Control"  # the folder still follows the name, there
        app.wait_until(lambda: pathlib.Path(window.np_dest.value).name.lower().startswith("lift"), 5)
        assert pathlib.Path(window.np_dest.value).parent == tmp_path / "elsewhere"
        window.np_dest.value = str(tmp_path / "mine")
        window._post(lambda: asked[0]([str(tmp_path / "elsewhere")], ""))
        app.wait_until(lambda: window.np_dest.value == str(tmp_path / "elsewhere" / "mine"), 5)
        window._post(lambda: asked[0]([], "no file dialogs here"))
        app.wait_until(lambda: window.np_message.value == "no file dialogs here", 5)


def test_without_a_last_parent_it_goes_beside_the_folder_opened_last(window, tmp_path):
    (tmp_path / "code/tool").mkdir(parents=True)
    RecentFolders().add(tmp_path / "code/tool")
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, _fake_template(tmp_path))
        app.wait_until(lambda: window.np_dest.value == str(tmp_path / "code" / "demo"), 10)


def test_a_last_parent_that_is_not_an_existing_folder_gives_home(window, tmp_path):
    window._new_project.store.set_last_parent(tmp_path / "gone")
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, _fake_template(tmp_path))
        app.wait_until(lambda: window.np_dest.value.startswith(str(pathlib.Path.home())), 10)


def test_the_folder_to_make_the_project_in_is_read_off_the_windows_thread(window, tmp_path, monkeypatch):
    side, gate, read_on = window._new_project, threading.Event(), []
    usual = side._recent.usual_parent
    parent = usual()

    def slow():
        read_on.append(threading.current_thread().name)
        gate.wait(10)
        return usual()

    monkeypatch.setattr(side._recent, "usual_parent", slow)
    with prism.headless(window, timeout=20) as app:
        _choose(app, window, _fake_template(tmp_path))
        app.wait_until(lambda: window.np_form_popup.open and read_on, 3)  # the form opens, the folder unread
        assert all(name.startswith("candide-new-project") for name in read_on)
        gate.set()
        app.wait_until(lambda: window.np_dest.value == str(parent / "demo"), 10)


def test_an_untrusted_template_asks_and_cancel_generates_nothing(window, tmp_path, monkeypatch):
    calls = []

    def refuse(template, dest, answers, *, unsafe=False, version=None):
        calls.append(unsafe)
        raise NeedsTrust(template.source)

    monkeypatch.setattr(module, "generate", refuse)
    template = _fake_template(tmp_path)
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, template)
        window.np_dest.value = str(tmp_path / "out")
        window.np_create.value += 1
        app.wait_until(lambda: window.np_trust_popup.open, 10)
        assert window.np_trust_text.value == trust_question(template.source)
        assert window.np_trust_text.value.startswith(
            "This template runs commands on your computer when it generates a project. Trust "
        )
        window.np_trust_no.value += 1
        app.wait_until(lambda: not window.np_trust_popup.open, 5)
    assert calls == [False] and not window._new_project.store.is_trusted(template.source)
    assert window._new_project.launched == []


def test_trust_generates_with_unsafe_and_remembers_the_trust(window, tmp_path, monkeypatch):
    calls = []

    def generate(template, dest, answers, *, unsafe=False, version=None):
        calls.append(unsafe)
        if not unsafe:
            raise NeedsTrust(template.source)
        dest.mkdir(parents=True)
        return Generated(dest, "git failed: no first commit")

    monkeypatch.setattr(module, "generate", generate)
    template = _fake_template(tmp_path)
    dest = tmp_path / "out"
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, template)
        window.np_dest.value = str(dest)
        window.np_create.value += 1
        app.wait_until(lambda: window.np_trust_popup.open, 10)
        window.np_trust_yes.value += 1
        app.wait_until(lambda: window._new_project.launched, 10)
    assert calls == [False, True]
    assert window._new_project.store.is_trusted(template.source)
    assert window._new_project.store.recent()[0].source == template.source
    assert window._new_project.notes == ["git failed: no first commit"]  # for the window that opens
    assert "git failed: no first commit" in window.status.value


def test_a_trusted_template_is_generated_unsafe_at_once(window, tmp_path, monkeypatch):
    calls = []

    def generate(template, dest, answers, *, unsafe=False, version=None):
        calls.append(unsafe)
        return Generated(dest)

    monkeypatch.setattr(module, "generate", generate)
    template = _fake_template(tmp_path)
    window._new_project.store.trust(template.source)
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, template)
        window.np_dest.value = str(tmp_path / "out")
        window.np_create.value += 1
        app.wait_until(lambda: window._new_project.launched, 10)
    assert calls == [True]


def test_an_online_source_is_remembered_and_listed_first_next_time(window, tmp_path, monkeypatch):
    monkeypatch.setattr(module, "generate", lambda t, d, a, **kw: Generated(d))
    _online(window, monkeypatch, None)
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, Template("gh:me/tpl", "gh:me/tpl", {}, False, False))
        app.wait_until(lambda: window.np_form_popup.open, 5)
        window.np_dest.value = str(tmp_path / "out")
        window.np_create.value += 1
        app.wait_until(lambda: window._new_project.launched, 10)
        window._menu_chosen("New Project…")
        app.wait_until(lambda: window.np_list_popup.open, 5)
        titles = window.np_list.to_list()
    assert titles[len(all_templates(window._new_project.store)) - 1] == "gh:me/tpl"


def test_an_error_stays_in_the_form_and_nothing_launches(window, tmp_path):
    (tmp_path / "taken").mkdir()
    (tmp_path / "taken" / "file").write_text("x")
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, _fake_template(tmp_path))
        window.np_dest.value = str(tmp_path / "taken")
        _create(app, window)
        assert "not empty" in window.np_message.value
        assert window.np_form_popup.open and window.np_ok.value
    assert window._new_project.launched == []


def _online(window, monkeypatch, result):
    def fetch(source, preset):
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(module, "fetch_questions", fetch)


def _questions(tmp_path, yml):
    folder = tmp_path / "q"
    folder.mkdir(exist_ok=True)
    (folder / "copier.yml").write_text(yml)
    return load_questions(folder / "copier.yml", {})


def test_templates_without_readable_questions_say_so(window, tmp_path, monkeypatch):
    _online(window, monkeypatch, None)
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, Template("gh:me/tpl", "gh:me/tpl", {}, False, False))
        app.wait_until(lambda: window.np_form_popup.open, 5)
    assert window.np_notice.value == module.CANNOT_SHOW


def test_an_online_template_gets_its_form_from_the_fetched_questions(window, tmp_path, monkeypatch):
    _online(window, monkeypatch, _questions(tmp_path, "project_name:\n  type: str\n  default: Net\n"))
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, Template("gh:me/tpl", "gh:me/tpl", {}, False, False))
        app.wait_until(lambda: window.np_form_popup.open, 5)
        assert [f.q.name for f in window._new_project._fields] == ["project_name"]
        assert window.np_notice.value == ""
        assert pathlib.Path(window.np_dest.value).name == "Net"


def test_a_failed_fetch_is_an_error_in_the_list_and_opens_no_form(window, monkeypatch):
    _online(window, monkeypatch, NewProjectError("Could not read gh:me/tpl: offline"))
    with prism.headless(window, timeout=10) as app:
        window._menu_chosen("New Project…")
        app.wait_until(lambda: window.np_list_popup.open, 5)
        window.np_source.value = "gh:me/tpl"
        window.np_next.value += 1
        app.wait_until(lambda: "offline" in window.np_list_message.value, 5)
        assert window.np_list_popup.open and not window.np_form_popup.open


def test_a_typed_tilde_folder_is_expanded(window, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # its name on Windows
    _fake_template(tmp_path, "tpl")
    with prism.headless(window, timeout=10) as app:
        window._menu_chosen("New Project…")
        window.np_source.value = "~/tpl"
        window.np_next.value += 1
        app.wait_until(lambda: window.np_form_popup.open, 5)
    assert [f.q.name for f in window._new_project._fields] == ["project_name"]


def test_a_multi_select_question_has_a_checkbox_per_choice_and_passes_the_chosen(window, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(module, "generate", lambda t, d, a, **kw: seen.append(a) or Generated(d))
    folder = tmp_path / "m"
    folder.mkdir()
    (folder / "copier.yml").write_text(
        "tags:\n  type: str\n  multiselect: true\n  choices: [a, b, c]\n  default: [a]\n"
    )
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, Template("M", str(folder), {}, False, False))
        field = window._new_project._fields[0]
        assert [box.value for box in field.boxes] == [True, False, False]
        field.boxes[2].value = True
        window.np_dest.value = str(tmp_path / "out")
        window.np_create.value += 1
        app.wait_until(lambda: window._new_project.launched, 10)
    assert seen == [{"tags": ["a", "c"]}]


def test_a_second_create_while_generating_does_nothing_and_editing_does_not_reenable_it(window, tmp_path, monkeypatch):
    gate, calls = threading.Event(), []

    def slow(template, dest, answers, **kw):
        calls.append(dest)
        gate.wait(10)
        return Generated(dest)

    monkeypatch.setattr(module, "generate", slow)
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, _fake_template(tmp_path))
        window.np_dest.value = str(tmp_path / "out")
        window.np_create.value += 1
        app.wait_until(lambda: calls, 5)
        window._new_project._fields[0].handle.value = "edited"
        assert not window.np_ok.value and not window.np_idle.value
        window._new_project.create()
        gate.set()
        app.wait_until(lambda: window._new_project.launched, 10)
    assert len(calls) == 1


def _stale_result(window, tmp_path, monkeypatch, outcome):
    gate = threading.Event()

    def slow(template, dest, answers, **kw):
        gate.wait(10)
        return outcome(template, dest)

    monkeypatch.setattr(module, "generate", slow)
    return gate


def _start_then_open_another_form(app, window, tmp_path, gate):
    _choose(app, window, _fake_template(tmp_path))
    window.np_dest.value = str(tmp_path / "out")
    window.np_create.value += 1
    app.wait_until(lambda: not window.np_idle.value, 5)
    window._menu_chosen("New Project…")
    _choose(app, window, _fake_template(tmp_path, "other"))
    gate.set()


def test_a_result_for_an_older_form_leaves_the_newer_form_alone_but_still_launches(window, tmp_path, monkeypatch):
    gate = _stale_result(window, tmp_path, monkeypatch, lambda t, d: Generated(d))
    with prism.headless(window, timeout=10) as app:
        _start_then_open_another_form(app, window, tmp_path, gate)
        app.wait_until(lambda: window.status.value.startswith("Opened"), 10)
        assert window.np_form_popup.open and window._new_project.launched == [tmp_path / "out"]
    assert window._new_project.store.recent()[0].source == str(tmp_path / "fake")


def test_a_stale_error_is_said_in_the_status_line(window, tmp_path, monkeypatch):
    def fail(template, dest):
        raise NewProjectError("disk full")

    gate = _stale_result(window, tmp_path, monkeypatch, fail)
    with prism.headless(window, timeout=10) as app:
        _start_then_open_another_form(app, window, tmp_path, gate)
        app.wait_until(lambda: "disk full" in window.status.value, 10)
        assert window._new_project.launched == []


def test_a_stale_needs_trust_is_said_in_the_status_line(window, tmp_path, monkeypatch):
    def refuse(template, dest):
        raise NeedsTrust(template.source)

    gate = _stale_result(window, tmp_path, monkeypatch, refuse)
    with prism.headless(window, timeout=10) as app:
        _start_then_open_another_form(app, window, tmp_path, gate)
        app.wait_until(lambda: "not trusted" in window.status.value, 10)
        assert window._new_project.launched == []


def test_a_failure_after_trust_reopens_the_form_with_the_error(window, tmp_path, monkeypatch):
    def generate(template, dest, answers, *, unsafe=False, version=None):
        if not unsafe:
            raise NeedsTrust(template.source)
        raise NewProjectError("task failed")

    monkeypatch.setattr(module, "generate", generate)
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, _fake_template(tmp_path))
        window.np_dest.value = str(tmp_path / "out")
        window.np_create.value += 1
        app.wait_until(lambda: window.np_trust_popup.open, 10)
        window.np_trust_yes.value += 1
        app.wait_until(lambda: window.np_message.value == "task failed", 10)
        assert window.np_form_popup.open


def test_a_template_with_copier_yaml_gets_its_form(window, tmp_path):
    folder = tmp_path / "yamlt"
    folder.mkdir()
    (folder / "copier.yaml").write_text("project_name:\n  type: str\n  default: demo\n")
    window._new_project.choose(Template("Y", str(folder), {}, False, False))
    assert window.np_notice.value == "" and len(window._new_project._fields) == 1


def test_a_launch_failure_is_a_status_not_an_exception(window, tmp_path, monkeypatch):
    monkeypatch.setattr(module, "generate", lambda t, d, a, **kw: Generated(d))

    def broken(folder, *, trust=False, note=""):
        raise OSError("no such python")

    window._new_project.launch = broken
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, _fake_template(tmp_path))
        window.np_dest.value = str(tmp_path / "out")
        window.np_create.value += 1
        app.wait_until(lambda: "could not open a window" in window.status.value, 10)


def test_the_new_folder_is_trusted_only_for_a_trusted_template(window, tmp_path, monkeypatch):
    monkeypatch.setattr(module, "generate", lambda t, d, a, **kw: Generated(d))
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, _fake_template(tmp_path))
        window.np_dest.value = str(tmp_path / "out1")
        window.np_create.value += 1
        app.wait_until(lambda: len(window._new_project.trusts) == 1, 10)
        window._new_project.store.trust(str(tmp_path / "fake"))
        _choose(app, window, _fake_template(tmp_path))
        window.np_dest.value = str(tmp_path / "out2")
        window.np_create.value += 1
        app.wait_until(lambda: len(window._new_project.trusts) == 2, 10)
    assert window._new_project.trusts == [False, True]


def test_a_validator_message_blocks_create(window, tmp_path):
    folder = tmp_path / "v"
    folder.mkdir()
    (folder / "copier.yml").write_text(
        "project_name:\n  type: str\n  default: ''\n  validator: \"{% if not project_name %}Name needed{% endif %}\"\n"
    )
    window._new_project.store.trust(str(folder))
    window._new_project.choose(Template("V", str(folder), {}, False, False))
    field = window._new_project._fields[0]
    assert field.error.value == "Name needed" and not window.np_ok.value
    field.handle.value = "x"
    assert field.error.value == "" and window.np_ok.value


def test_the_destination_follows_the_name_until_edited(window, tmp_path):
    folder = tmp_path / "s"
    folder.mkdir()
    (folder / "copier.yml").write_text("project_name:\n  type: str\n  default: Demo\nproject_slug:\n  type: str\n  default: \"{{ project_name | lower }}\"\n")
    window._new_project.store.trust(str(folder))
    window._new_project.choose(Template("S", str(folder), {}, False, False))
    name, slug = window._new_project._fields
    assert pathlib.Path(window.np_dest.value).name == "demo"
    name.handle.value = "Other"
    assert slug.handle.value == "other" and pathlib.Path(window.np_dest.value).name == "other"
    window.np_dest.value = str(tmp_path / "mine")
    name.handle.value = "Third"
    assert window.np_dest.value == str(tmp_path / "mine")


def test_a_template_cannot_send_the_new_folder_elsewhere(window, tmp_path, monkeypatch):
    looked = []
    monkeypatch.setattr(module, "taken", lambda dest: looked.append(dest) or "")
    template = _fake_template(tmp_path)
    (tmp_path / "fake" / "copier.yml").write_text("project_name:\n  type: str\n  default: //computer/share\n")
    with prism.headless(window, timeout=10) as app:
        window._post(lambda: window._new_project.choose(template))
        app.wait_until(lambda: looked, 5)
        assert {dest.name for dest in looked} == {"_computer_share"}


def test_a_folder_that_is_already_there_is_said_before_create(window, tmp_path):
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "a.txt").write_text("mine")
    with prism.headless(window, timeout=10) as app:
        window._post(lambda: window._new_project.choose(_fake_template(tmp_path)))
        app.wait_until(lambda: window.np_form_popup.open or window._new_project._template is not None, 5)
        window.np_dest.value = str(tmp_path / "full")
        app.wait_until(lambda: "already exists and is not empty" in window.np_message.value, 5)
        window.np_dest.value = str(tmp_path / "new")
        app.wait_until(lambda: window.np_message.value == "", 5)


def test_project_new_generates_without_ui_and_never_grants_trust(window, tmp_path, monkeypatch):
    seen = []

    def generate(template, dest, answers, *, unsafe=False, version=None):
        seen.append((unsafe, answers))
        if not unsafe:
            raise NeedsTrust(template.source)
        return Generated(dest)

    monkeypatch.setattr(module, "generate", generate)
    run = window.core.commands.run
    with pytest.raises(Exception, match="not trusted"):
        run("project.new", template="gh:me/tpl", destination=str(tmp_path / "a"))
    assert not window._new_project.store.is_trusted("gh:me/tpl")
    window._new_project.store.trust("gh:me/tpl")
    assert run("project.new", template="gh:me/tpl", destination=str(tmp_path / "a"), answers={"x": 1}) == str(tmp_path / "a")
    assert seen[-1] == (True, {"x": 1})


@needs_templates
def test_project_new_makes_a_shipped_template_by_title(window, tmp_path):
    folder = window.core.commands.run("project.new", template="PRISM Python app", destination=str(tmp_path / "p"))
    assert (tmp_path / "p" / "pyproject.toml").exists() and folder == str(tmp_path / "p")


def _jinja_template(tmp_path):
    folder = tmp_path / "jinja"
    folder.mkdir()
    (folder / "copier.yml").write_text(
        "project_name:\n  type: str\n  default: demo\n"
        "slug:\n  type: str\n  default: '{{ project_name | upper }}'\n"
    )
    return Template("Jinja", str(folder), {}, False, False)


def _slug(window):
    return window._new_project._fields[1].value()


def test_an_untrusted_form_never_calls_jinja(window, tmp_path, monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("Jinja was called")

    monkeypatch.setattr(copier_form._environment(), "from_string", boom)
    window._new_project.choose(_jinja_template(tmp_path))
    assert _slug(window) == "" and window._new_project._fields[0].value() == "demo"


def test_a_trusted_form_renders_and_follows(window, tmp_path):
    template = _jinja_template(tmp_path)
    window._new_project.store.trust(template.source)
    window._new_project.choose(template)
    assert _slug(window) == "DEMO"


def test_questions_that_changed_since_the_form_was_last_open_are_asked(window, tmp_path):
    template = _fake_template(tmp_path)
    with prism.headless(window, timeout=10):
        window._new_project.choose(template)
        first = window._new_project._fields
        window._new_project.choose(template)
        assert window._new_project._fields is first
        (pathlib.Path(template.source) / "copier.yml").write_text(
            "project_name:\n  type: str\n  default: other\nflavour:\n  type: str\n  default: mint\n"
        )
        window._new_project.choose(template)
        assert [(f.q.name, f.value()) for f in window._new_project._fields] == [("project_name", "other"), ("flavour", "mint")]


def test_a_trusted_repository_on_disk_is_asked_about_its_release_as_copier_uses_that(window, tmp_path, monkeypatch):
    _online(window, monkeypatch, _questions(tmp_path, "of_the_release:\n  type: str\n"))
    template = _fake_template(tmp_path)
    (pathlib.Path(template.source) / ".git").mkdir()
    with prism.headless(window, timeout=10) as app:
        window._new_project.choose(template)  # not trusted: Copier gets a copy of the folder as it is
        assert [f.q.name for f in window._new_project._fields] == ["project_name"]
        window.np_form_popup.open = False
        window._new_project.store.trust(template.source)
        _choose(app, window, template)
        app.wait_until(lambda: window.np_form_popup.open, 5)
        assert [f.q.name for f in window._new_project._fields] == ["of_the_release"]


def _closing(window, begun, gate):
    """Closes the window on a thread, once the worker is at its work; the thread, and whether it still waits a moment later."""
    assert begun.wait(10)
    closing = threading.Thread(target=window._new_project.stop)
    closing.start()
    closing.join(0.5)
    waits = closing.is_alive()
    gate.set()
    closing.join(10)
    return waits


def test_closing_does_not_wait_for_a_template_being_read(window, monkeypatch):
    begun, gate = threading.Event(), threading.Event()

    def slow(_source, _preset):
        begun.set()
        gate.wait(20)

    monkeypatch.setattr(module, "fetch_questions", slow)
    with prism.headless(window, timeout=30):
        window._new_project.choose(Template("Far", "https://example.org/far.git", {}, False, False))
        assert not _closing(window, begun, gate)


def test_a_project_being_made_as_the_window_closes_is_made_and_among_the_recent_ones(window, tmp_path, monkeypatch):
    begun, gate = threading.Event(), threading.Event()

    def slow(_template, dest, _answers, **_how):
        begun.set()
        gate.wait(20)
        dest.mkdir()
        return Generated(dest, "")

    monkeypatch.setattr(module, "generate", slow)
    with prism.headless(window, timeout=30) as app:
        _choose(app, window, _fake_template(tmp_path))
        app.wait_until(lambda: window.np_form_popup.open, 5)
        window.np_dest.value = str(tmp_path / "made")
        window.np_create.value += 1
        assert _closing(window, begun, gate)
    assert tmp_path / "made" in RecentFolders().folders()


def test_the_folder_picked_is_for_that_form_only(window, tmp_path, monkeypatch):
    (tmp_path / "picked").mkdir()
    side = window._new_project
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, _fake_template(tmp_path))
        app.wait_until(lambda: window.np_form_popup.open, 5)
        side._parent_picked([str(tmp_path / "picked")], "")
        app.wait_until(lambda: window.np_dest.value == str(tmp_path / "picked/demo"), 5)
        window.np_form_popup.open = False
        _choose(app, window, _fake_template(tmp_path))
        app.wait_until(lambda: window.np_dest.value == str(pathlib.Path.home() / "demo"), 5)


def test_typing_reads_the_recent_folders_once_a_form(window, tmp_path, monkeypatch):
    side, asked = window._new_project, []
    usual = side._recent.usual_parent
    monkeypatch.setattr(side._recent, "usual_parent", lambda: (asked.append(1), usual())[1])
    with prism.headless(window, timeout=10) as app:
        _choose(app, window, _fake_template(tmp_path))
        app.wait_until(lambda: window.np_form_popup.open, 5)
        for name in ("a", "ab", "abc"):
            side._fields[0].handle.value = name
            app.wait_until(lambda: window.np_dest.value.endswith(f"/{name}") or window.np_dest.value.endswith(f"\\{name}"), 5)
    assert len(asked) == 1
