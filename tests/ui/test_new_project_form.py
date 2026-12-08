"""A popup whose form fields come from a list chosen when it opens (one list per template)."""

import pytest

prism = pytest.importorskip("prism")


def _text_field(model, name, default=""):
    descriptor = prism.text_field(default)
    descriptor.name = name
    return descriptor.__get__(model)


def _checkbox(model, name, default=False):
    descriptor = prism.checkbox(default)
    descriptor.name = name
    return descriptor.__get__(model)


class QuestionForm(prism.Model):
    popup = prism.popup(modal=True)

    def __init__(self):
        super().__init__()
        self.questions: list[str] = []
        self.builds = 0

    def view(self, vb):
        vb.popup(self.popup, self._content)

    def _content(self, vb):
        self.builds += 1
        vb.form(lambda: [self._row(vb, name) for name in self.questions])

    def _row(self, vb, name):
        vb.form_row(name, _text_field(self, f"answer_{name}"))

    def ask(self, questions):
        self.questions = questions
        self.popup.open = True


def _typed_into_nth_field(app, number):
    """The open popup focuses its first field; each Tab moves on, and wraps after the last.
    So the running app's own focus order decides which field gets the text: with only two
    rows built, the second Tab would wrap back to the first."""
    app.press_keys(["Tab"] * (number - 1))
    app.type_text("x")


def test_the_reopened_popup_lays_out_the_new_row():
    form = QuestionForm()
    with prism.headless(form) as app:
        form.ask(["name", "author"])
        app.wait_until(lambda: form.builds >= 1, 5)
        form.popup.open = False
        app.wait_until(lambda: not form.popup.open, 5)
        built = form.builds
        form.ask(["name", "author", "license"])
        app.wait_until(lambda: form.builds > built, 5)
        _typed_into_nth_field(app, 3)
        app.wait_until(lambda: _text_field(form, "answer_license").value == "x", 5)
    assert _text_field(form, "answer_name").value == ""


def test_the_labels_shown_are_those_of_the_current_questions():
    form = QuestionForm()
    form.ask(["name", "author"])
    assert {"name", "author"} <= set(prism._texts(form))
    assert "license" not in prism._texts(form)
    form.ask(["name", "author", "license"])
    assert "license" in prism._texts(form)


def test_a_row_can_be_hidden_by_a_flag():
    class Gated(QuestionForm):
        def _row(self, vb, name):
            flag = _checkbox(self, f"show_{name}", name != "secret")
            vb.visible_if(
                flag,
                lambda: vb.form_row(name, _text_field(self, f"answer_{name}")),
            )

    form = Gated()
    form.ask(["name", "secret"])
    shown = prism._texts(form)
    assert "name" in shown and "secret" not in shown
    _checkbox(form, "show_secret").value = True
    assert "secret" in prism._texts(form)


def test_a_default_follows_the_answer_it_is_computed_from():
    form = QuestionForm()
    form.ask(["name", "slug"])
    name = _text_field(form, "answer_name")
    slug = _text_field(form, "answer_slug")
    name.observe(lambda value: setattr(slug, "value", value.lower().replace(" ", "-")))
    name.value = "My App"
    assert slug.value == "my-app"
