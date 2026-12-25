import pytest
import prism

from candide.core.copier_form import (
    Question, changed_answers, code_name, default_of, error_of, load_questions, render, visible,
)


def _load(tmp_path, text, preset=None):
    path = tmp_path / "copier.yml"
    path.write_text(text)
    return load_questions(path, preset or {})


def _one(tmp_path, body):
    (q,) = _load(tmp_path, "q:\n" + "".join(f"  {line}\n" for line in body.splitlines()))
    return q


def test_str_int_float_path_are_text(tmp_path):
    for t in ("str", "int", "float", "path"):
        assert _one(tmp_path, f"type: {t}").kind == "text"


def test_bool_is_a_checkbox(tmp_path):
    assert _one(tmp_path, "type: bool\ndefault: true").kind == "bool"


def test_choices_dict_and_list(tmp_path):
    q = _one(tmp_path, "type: str\nchoices:\n  A app: a\n  B app: b")
    assert (q.kind, q.choices) == ("choice", (("A app", "a"), ("B app", "b")))
    q = _one(tmp_path, "type: str\nchoices: [x, y]")
    assert q.choices == (("x", "x"), ("y", "y"))


def test_multiselect_is_multi_and_keeps_its_list_default(tmp_path):
    q = _one(tmp_path, "type: str\nmultiselect: true\nchoices: [x, y]\ndefault: [x]")
    assert (q.kind, q.default) == ("multi", ["x"])


def test_secret(tmp_path):
    assert _one(tmp_path, "type: str\nsecret: true").kind == "secret"


def test_label_is_help_else_name(tmp_path):
    assert _one(tmp_path, "type: str\nhelp: Pick one").label == "Pick one"
    assert _one(tmp_path, "type: str").label == "q"


def test_skipped_questions(tmp_path):
    qs = _load(tmp_path, """
_subdirectory: x
a: {type: str, when: false}
b: {type: yaml}
c: {type: str, default: {k: v}}
d: {type: str}
e: {type: str}
""", preset={"e": "v"})
    assert [q.name for q in qs] == ["d"]


def test_include_file_does_not_load(tmp_path):
    assert _load(tmp_path, "!include other.yml\n") is None


def test_when_and_visible(tmp_path):
    qs = _load(tmp_path, """
kind: {type: str, default: a}
t: {type: str, when: "{{ kind == 'a' }}"}
""")
    t = qs[1]
    assert visible(t, {"kind": "a"}) and not visible(t, {"kind": "b"})


def test_prism_template_with_preset_hides_targets():
    path = prism.project_template_dir() / "copier.yml"
    qs = load_questions(path, {"kind": "python_app"})
    names = [q.name for q in qs]
    assert "kind" not in names and "prism_ref" not in names
    targets = next(q for q in qs if q.name == "targets")
    assert not visible(targets, {"kind": "python_app"})
    assert visible(targets, {"kind": "cpp_app"})


def test_slug_follows_name():
    path = prism.project_template_dir() / "copier.yml"
    slug = next(q for q in load_questions(path, {}) if q.name == "project_slug")
    assert default_of(slug, {"project_name": "My App"}) == "my_app"


def test_unknown_filter_gives_none(tmp_path):
    q = _one(tmp_path, "type: str\ndefault: '{{ x | nosuchfilter }}'")
    assert default_of(q, {"x": 1}) is None


def test_default_may_reference_a_later_question(tmp_path):
    q = _one(tmp_path, "type: str\ndefault: '{{ later }}'")
    assert default_of(q, {}) is None


def test_sandbox_escape_is_none():
    assert render("{{ ''.__class__.__mro__ }}", {}) is None
    assert render("{{ x.__class__ }}", {"x": 1}) is None


def test_render_passes_non_strings_through():
    assert render(True, {}) is True
    assert render("{{ a }}-b", {"a": "x"}) == "x-b"


def test_error_of(tmp_path):
    q = _one(tmp_path, "type: str\nvalidator: '{% if not q %}Required.{% endif %} '")
    assert error_of(q, {"q": ""}) == "Required."
    assert error_of(q, {"q": "x"}) == ""
    bad = Question("q", "q", "text", (), "", True, "{{ 1 | nosuch }}")
    assert error_of(bad, {}) == ""


def test_changed_answers_drops_untouched_and_keeps_preset(tmp_path):
    qs = _load(tmp_path, "a: {type: str, default: x}\nb: {type: str, default: y}\n")
    got = changed_answers(qs, {"a": "x", "b": "z"}, {"a": "x", "b": "y"}, {"kind": "k"})
    assert got == {"b": "z", "kind": "k"}


def test_unrenderable_default_with_untouched_field_is_not_passed(tmp_path):
    qs = _load(tmp_path, "s: {type: str, default: '{{ x | nosuchfilter }}'}\n")
    assert changed_answers(qs, {"s": ""}, {"s": default_of(qs[0], {})}) == {}


def test_changed_answers_drops_hidden_questions(tmp_path):
    qs = _load(tmp_path, "t: {type: str, when: false_ish, default: a}\n".replace("false_ish", "'{{ 1 == 2 }}'"))
    assert changed_answers(qs, {"t": "z"}, {"t": "a"}) == {}


def test_int_default_equals_its_text(tmp_path):
    qs = _load(tmp_path, "port: {type: int, default: 8080}\n")
    assert changed_answers(qs, {"port": "8080"}, {"port": 8080}) == {}
    assert changed_answers(qs, {"port": "81"}, {"port": 8080}) == {"port": "81"}


def test_non_utf8_file_is_none(tmp_path):
    path = tmp_path / "copier.yml"
    path.write_bytes(b"q: \xff\xfe\n")
    assert load_questions(path, {}) is None


def test_deep_nesting_is_none(tmp_path):
    path = tmp_path / "copier.yml"
    path.write_text("[" * 5000)
    assert load_questions(path, {}) is None


def test_oversized_file_is_none(tmp_path):
    path = tmp_path / "copier.yml"
    path.write_text("q: {type: str}\n" + "# pad\n" * 60_000)
    assert load_questions(path, {}) is None


def test_a_malformed_question_is_skipped_not_fatal(tmp_path):
    questions = _load(tmp_path, "a: {type: [x]}\nb: {choices: 5}\nc: {choices: 'x y'}\nd: {type: str}\n")
    assert [q.name for q in questions] == ["d"]


def test_questions_file_prefers_yml_and_falls_back_to_yaml(tmp_path):
    from candide.core.copier_form import questions_file

    (tmp_path / "copier.yaml").write_text("")
    assert questions_file(tmp_path).name == "copier.yaml"
    (tmp_path / "copier.yml").write_text("")
    assert questions_file(tmp_path).name == "copier.yml"


def test_a_choice_mapping_without_value_is_skipped(tmp_path):
    questions = _load(tmp_path, "a: {choices: {A: {label: 1}}}\nd: {type: str}\n")
    assert [q.name for q in questions] == ["d"]


def test_untrusted_jinja_default_is_left_empty_and_plain_default_shows(tmp_path):
    jinja = _one(tmp_path, "type: str\ndefault: '{{ project_name | upper }}'")
    plain = Question("p", "p", "text", (), "demo", True, None)
    assert default_of(jinja, {"project_name": "a"}, live=True) == "A"
    assert default_of(jinja, {"project_name": "a"}, live=False) is None
    assert default_of(plain, {}, live=False) == "demo"


def test_untrusted_jinja_when_is_shown_and_constant_false_still_hides(tmp_path):
    q = Question("t", "t", "text", (), "", "{{ kind == 'a' }}", None)
    assert not visible(q, {"kind": "b"}, live=True)
    assert visible(q, {"kind": "b"}, live=False)
    hidden = Question("t", "t", "text", (), "", False, None)
    assert not visible(hidden, {}, live=False)


def test_untrusted_jinja_validator_shows_no_error(tmp_path):
    q = _one(tmp_path, "type: str\nvalidator: '{% if not q %}Required.{% endif %}'")
    assert error_of(q, {"q": ""}, live=True) == "Required."
    assert error_of(q, {"q": ""}, live=False) == ""


def test_untrusted_choices_and_help_stay_raw(tmp_path):
    q = _one(tmp_path, "help: '{{ x }}'\nchoices: ['{{ a }}', b]")
    assert q.label == "{{ x }}" and q.choices[0] == ("{{ a }}", "{{ a }}")


def test_a_code_name_is_made_of_plain_letters_and_a_good_one_stays():
    assert [code_name(text) for text in ("modèle_d'été", "p_3d_tool!", "my-tool", "_x", "日本")] == ["modele_d_ete", "p_3d_tool", "my-tool", "_x", ""]
