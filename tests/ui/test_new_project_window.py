"""File > New Project…: the template list, the form, generation on a worker, the trust question
and the new window; Copier and the new process are real only where a test says so."""

import prism
import pytest

from candide.app import build_window
from candide.core.copier_form import Question
from candide.core.core import open_workspace
from candide.core.new_project import Generated, NeedsTrust
from candide.core.templates import Template, TemplateStore, shipped_templates
from candide.ui import new_project as module
from candide.ui.new_project import trust_question

needs_templates = pytest.mark.skipif(not shipped_templates(), reason="this prism-gui ships no templates")


@pytest.fixture
def window(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    w = build_window(open_workspace(root))
    w._new_project.launched = []
    w._new_project.launch = w._new_project.launched.append
    yield w
    w.close()


def _create(app, window):
    window.np_create.value += 1
    app.wait_until(lambda: not window.np_form_popup.open or window.np_message.value not in ("", "Generating…"), 10)


def _fake_template(tmp_path, name="fake"):
    folder = tmp_path / name
    folder.mkdir()
    (folder / "copier.yml").write_text("project_name:\n  type: str\n  default: demo\n")
    return Template("Fake", str(folder), {}, False, False)


def test_the_file_menu_offers_new_project_and_opens_the_list(window):
    with prism.headless(window, timeout=10) as app:
        window._menu_chosen("New Project…")
        app.wait_until(lambda: window.np_list_popup.open, 5)
        assert window.np_list.to_list() == [t.title for t in shipped_templates()]


def test_the_start_panel_button_opens_the_list(window):
    with prism.headless(window, timeout=10) as app:
        window.np_start_button.value += 1
        app.wait_until(lambda: window.np_list_popup.open, 5)


@needs_templates
def test_choosing_the_python_app_and_creating_launches_the_new_folder(window, tmp_path):
    python_app = next(t for t in shipped_templates() if t.title == "PRISM Python app")
    dest = tmp_path / "made" / "demo"
    with prism.headless(window, timeout=10) as app:
        window._new_project.choose(python_app)
        app.wait_until(lambda: window.np_form_popup.open, 5)
        window.np_dest.value = str(dest)
        _create(app, window)
        app.wait_until(lambda: window._new_project.launched, 30)
    assert window._new_project.launched == [dest]
    assert (dest / "pyproject.toml").exists()
    assert window.status.value.startswith(f"Opened {dest} in a new window")


def test_the_default_destination_is_the_last_parent_or_home_with_the_name(window, tmp_path):
    window._new_project.store.set_last_parent(tmp_path)
    window._new_project.choose(_fake_template(tmp_path))
    assert window.np_dest.value == str(tmp_path / "demo")


def test_a_last_parent_that_is_not_an_existing_folder_gives_home(window, tmp_path):
    window._new_project.store.set_last_parent(tmp_path / "gone")
    window._new_project.choose(_fake_template(tmp_path))
    assert window.np_dest.value.startswith(str(__import__("pathlib").Path.home()))


def test_an_untrusted_template_asks_and_cancel_generates_nothing(window, tmp_path, monkeypatch):
    calls = []

    def refuse(template, dest, answers, *, unsafe=False, version=None):
        calls.append(unsafe)
        raise NeedsTrust(template.source)

    monkeypatch.setattr(module, "generate", refuse)
    template = _fake_template(tmp_path)
    with prism.headless(window, timeout=10) as app:
        window._new_project.choose(template)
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
        window._new_project.choose(template)
        window.np_dest.value = str(dest)
        window.np_create.value += 1
        app.wait_until(lambda: window.np_trust_popup.open, 10)
        window.np_trust_yes.value += 1
        app.wait_until(lambda: window._new_project.launched, 10)
    assert calls == [False, True]
    assert window._new_project.store.is_trusted(template.source)
    assert window._new_project.store.recent()[0].source == template.source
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
        window._new_project.choose(template)
        window.np_dest.value = str(tmp_path / "out")
        window.np_create.value += 1
        app.wait_until(lambda: window._new_project.launched, 10)
    assert calls == [True]


def test_an_online_source_is_remembered_and_listed_first_next_time(window, tmp_path, monkeypatch):
    monkeypatch.setattr(module, "generate", lambda t, d, a, **kw: Generated(d))
    with prism.headless(window, timeout=10) as app:
        window._new_project.choose(Template("gh:me/tpl", "gh:me/tpl", {}, False, False))
        window.np_dest.value = str(tmp_path / "out")
        window.np_create.value += 1
        app.wait_until(lambda: window._new_project.launched, 10)
        window._menu_chosen("New Project…")
        app.wait_until(lambda: window.np_list_popup.open, 5)
        titles = window.np_list.to_list()
    assert titles[len(shipped_templates())] == "gh:me/tpl"


def test_an_error_stays_in_the_form_and_nothing_launches(window, tmp_path):
    (tmp_path / "taken").mkdir()
    (tmp_path / "taken" / "file").write_text("x")
    with prism.headless(window, timeout=10) as app:
        window._new_project.choose(_fake_template(tmp_path))
        window.np_dest.value = str(tmp_path / "taken")
        _create(app, window)
        assert "not empty" in window.np_message.value
        assert window.np_form_popup.open and window.np_ok.value
    assert window._new_project.launched == []


def test_templates_without_readable_questions_say_so(window, tmp_path):
    window._new_project.choose(Template("gh:me/tpl", "gh:me/tpl", {}, False, False))
    assert window.np_notice.value == module.CANNOT_SHOW


def test_a_validator_message_blocks_create(window, tmp_path):
    folder = tmp_path / "v"
    folder.mkdir()
    (folder / "copier.yml").write_text(
        "project_name:\n  type: str\n  default: ''\n  validator: \"{% if not project_name %}Name needed{% endif %}\"\n"
    )
    window._new_project.choose(Template("V", str(folder), {}, False, False))
    field = window._new_project._fields[0]
    assert field.error.value == "Name needed" and not window.np_ok.value
    field.handle.value = "x"
    assert field.error.value == "" and window.np_ok.value


def test_the_destination_follows_the_name_until_edited(window, tmp_path):
    folder = tmp_path / "s"
    folder.mkdir()
    (folder / "copier.yml").write_text("project_name:\n  type: str\n  default: Demo\nproject_slug:\n  type: str\n  default: \"{{ project_name | lower }}\"\n")
    window._new_project.choose(Template("S", str(folder), {}, False, False))
    name, slug = window._new_project._fields
    assert window.np_dest.value.endswith("/demo")
    name.handle.value = "Other"
    assert slug.handle.value == "other" and window.np_dest.value.endswith("/other")
    window.np_dest.value = str(tmp_path / "mine")
    name.handle.value = "Third"
    assert window.np_dest.value == str(tmp_path / "mine")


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
