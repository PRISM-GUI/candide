import pytest

from candide.core.documents import Documents, NotTextError
from candide.core.languages import Languages
from candide.core.workspace import Workspace


def _documents(root):
    return Documents(Languages.load_builtin(), workspace=Workspace(root))


def test_documents_requires_a_workspace():
    with pytest.raises(TypeError):
        Documents(Languages.load_builtin())


def test_change_bumps_the_version(tmp_path):
    source = tmp_path / "a.py"
    source.write_text("x = 1\n")
    documents = _documents(tmp_path)

    opened = documents.open("a.py")
    changed = documents.change("a.py", "x = 2\n")

    assert opened.path == "a.py"
    assert opened.version == 0
    assert opened.language == "python"
    assert changed.version == 1
    assert changed.text == "x = 2\n"
    assert documents.get("a.py") == changed


def test_open_reads_through_the_workspace_not_the_cwd(tmp_path, monkeypatch):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    documents = _documents(tmp_path)

    assert documents.open("src/a.py").text == "x = 1\n"
    assert documents.get("src/a.py") is not None


def test_observers_hear_open_change_close(tmp_path):
    source = tmp_path / "a.py"
    source.write_text("x = 1\n")
    documents = _documents(tmp_path)
    seen = []
    documents.observe(lambda event, document: seen.append((event, document)))

    documents.open("a.py")
    documents.change("a.py", "x = 2\n")
    documents.close("a.py")

    assert [event for event, _ in seen] == ["open", "change", "close"]
    assert seen[0][1].version == 0
    assert seen[1][1].version == 1
    assert seen[2][1].path == "a.py"
    assert seen[2][1].version == 1
    assert documents.get("a.py") is None


def test_a_raising_observer_does_not_stop_the_others(tmp_path):
    source = tmp_path / "a.py"
    source.write_text("x = 1\n")
    documents = _documents(tmp_path)
    seen = []

    def explode(event, document):
        raise RuntimeError("boom")

    documents.observe(explode)
    documents.observe(lambda event, document: seen.append(event))

    documents.open("a.py")

    assert seen == ["open"]


def test_reopening_returns_the_document_already_open(tmp_path):
    source = tmp_path / "a.py"
    source.write_text("x = 1\n")
    documents = _documents(tmp_path)
    documents.open("a.py")
    changed = documents.change("a.py", "x = 2\n")

    again = documents.open("a.py")

    assert again is changed
    assert again.text == "x = 2\n"
    assert again.version == 1


def test_get_outside_the_workspace_returns_none(tmp_path):
    documents = _documents(tmp_path)

    assert documents.get(str(tmp_path.parent / "outside.py")) is None
    assert documents.get("/etc/hostname") is None


def test_open_outside_the_workspace_still_raises(tmp_path):
    documents = _documents(tmp_path)

    with pytest.raises(ValueError):
        documents.open(str(tmp_path.parent / "outside.py"))


def test_open_refuses_a_binary_file_and_keeps_it_closed(tmp_path):
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
    documents = _documents(tmp_path)

    with pytest.raises(NotTextError):
        documents.open("logo.png")

    assert documents.get("logo.png") is None


def test_releasing_a_leased_document_closes_it(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    documents = Documents(Languages.load_builtin(), Workspace(tmp_path))
    documents.open("a.py", lease=True)
    documents.release("a.py")
    assert documents.get("a.py") is None


def test_a_document_opened_without_a_lease_survives_release(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    documents = Documents(Languages.load_builtin(), Workspace(tmp_path))
    documents.open("a.py", lease=True)
    documents.open("a.py")
    documents.release("a.py")
    assert documents.get("a.py") is not None
    documents.close("a.py")
    documents.open("a.py", lease=True)
    documents.release("a.py")
    assert documents.get("a.py") is None


def test_an_open_that_failed_does_not_keep_a_leased_one_open(tmp_path):
    (tmp_path / "a.py").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
    documents = _documents(tmp_path)
    with pytest.raises(NotTextError):
        documents.open("a.py")
    (tmp_path / "a.py").write_text("x = 1\n")

    documents.open("a.py", lease=True)
    documents.release("a.py")

    assert documents.get("a.py") is None


def test_a_text_that_is_no_file_is_known_but_not_among_the_files(tmp_path):
    documents = Documents(Languages.load_builtin(), Workspace(tmp_path))
    told = []
    documents.observe(lambda event, document: told.append((event, document.path, document.text)))
    documents.open_text("a.ipynb.cells.py", "python", "a")
    documents.change("a.ipynb.cells.py", "b")
    assert documents.get("a.ipynb.cells.py").text == "b" and documents.texts() == {}
    assert not documents.is_file("a.ipynb.cells.py") and documents.is_file("a.py")
    documents.close("a.ipynb.cells.py")
    assert [event for event, *_ in told] == ["open", "change", "close"] and documents.is_file("a.ipynb.cells.py")
