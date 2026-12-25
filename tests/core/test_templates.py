import json
import pathlib

import prism

from candide.core.templates import Template, TemplateStore, all_templates, shipped_templates


def test_shipped_templates_are_the_two_prism_kinds(monkeypatch, tmp_path):
    monkeypatch.setattr(prism, "project_template_dir", lambda: tmp_path, raising=False)
    assert shipped_templates() == [
        Template("PRISM C++ app", str(tmp_path), {"kind": "cpp_app"}, True, True),
        Template("PRISM Python app", str(tmp_path), {"kind": "python_app"}, True, True),
    ]


def test_an_older_prism_without_templates_ships_none(monkeypatch):
    monkeypatch.delattr(prism, "project_template_dir", raising=False)
    assert shipped_templates() == []


def test_remembering_twice_keeps_one_entry_at_the_front(tmp_path):
    store = TemplateStore(tmp_path / "templates.json")
    store.remember("gh:a/b")
    store.remember("gh:c/d")
    store.remember("gh:a/b")
    assert [t.source for t in store.recent()] == ["gh:a/b", "gh:c/d"]
    assert not store.recent()[0].shipped


def test_trust_persists_across_stores(tmp_path):
    path = tmp_path / "templates.json"
    TemplateStore(path).trust("gh:a/b")
    assert TemplateStore(path).is_trusted("gh:a/b")
    assert not TemplateStore(path).is_trusted("gh:c/d")


def test_a_recent_template_reports_its_trust(tmp_path):
    store = TemplateStore(tmp_path / "templates.json")
    store.remember("gh:a/b")
    store.trust("gh:a/b")
    assert store.recent()[0].trusted


def test_a_corrupt_file_reads_as_empty(tmp_path):
    path = tmp_path / "templates.json"
    path.write_text("{nope", encoding="utf-8")
    store = TemplateStore(path)
    assert store.recent() == []
    assert not store.is_trusted("x")
    assert store.last_parent() is None


def test_a_file_of_the_wrong_shape_reads_as_empty(tmp_path):
    path = tmp_path / "templates.json"
    path.write_text('{"recent": 3, "trusted": "x", "last_parent": 4}', encoding="utf-8")
    store = TemplateStore(path)
    assert store.recent() == [] and not store.is_trusted("x") and store.last_parent() is None


def test_the_last_parent_is_remembered_and_keeps_the_rest(tmp_path):
    path = tmp_path / "templates.json"
    store = TemplateStore(path)
    store.remember("gh:a/b")
    store.set_last_parent(tmp_path / "projects")
    again = TemplateStore(path)
    assert again.last_parent() == tmp_path / "projects"
    assert [t.source for t in again.recent()] == ["gh:a/b"]


def test_the_default_store_lives_in_user_settings():
    from candide.core.trust import user_settings

    store = TemplateStore()
    store.remember("gh:a/b")
    assert (user_settings() / "templates.json").is_file()


def test_all_templates_lists_shipped_first(monkeypatch, tmp_path):
    monkeypatch.setattr(prism, "project_template_dir", lambda: tmp_path, raising=False)
    store = TemplateStore(tmp_path / "templates.json")
    store.remember("gh:a/b")
    titles = [t.title for t in all_templates(store)]
    assert titles == ["C++ or C project", "Python package", "Rust crate", "Fortran project", "TypeScript for Node", "FPGA module", "FPGA board", "Microcontroller board", "PRISM C++ app", "PRISM Python app", "gh:a/b"]


def test_a_broken_install_without_the_template_folder_ships_none(monkeypatch):
    def missing():
        raise FileNotFoundError("templates")

    monkeypatch.setattr(prism, "project_template_dir", missing, raising=False)
    assert shipped_templates() == []


def test_only_the_last_ones_used_are_kept(tmp_path):
    store = TemplateStore(tmp_path / "templates.json")
    for n in range(30):
        store.remember(f"gh:a/{n}")
    assert [t.source for t in store.recent()] == [f"gh:a/{n}" for n in range(29, 19, -1)]
    assert len(json.loads(store.path.read_text())["recent"]) == 10


def test_a_folder_that_is_gone_is_not_offered(tmp_path):
    store = TemplateStore(tmp_path / "templates.json")
    (tmp_path / "there").mkdir()
    for source in (str(tmp_path / "there"), str(tmp_path / "gone"), "https://example.org/x.git"):
        store.remember(source)
    assert [t.source for t in store.recent()] == ["https://example.org/x.git", str(tmp_path / "there")]
