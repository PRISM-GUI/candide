import pathlib

from candide.core.documents import Documents
from candide.core.languages import Languages


def test_change_bumps_the_version(tmp_path):
    source = tmp_path / "a.py"
    source.write_text("x = 1\n")
    documents = Documents(Languages.load_builtin())

    opened = documents.open(str(source))
    changed = documents.change(str(source), "x = 2\n")

    assert opened.version == 0
    assert opened.language == "python"
    assert changed.version == 1
    assert changed.text == "x = 2\n"
    assert documents.get(str(source)) == changed


def test_observers_hear_open_change_close(tmp_path):
    source = tmp_path / "a.py"
    source.write_text("x = 1\n")
    documents = Documents(Languages.load_builtin())
    seen = []
    documents.observe(lambda event, document: seen.append((event, document)))

    documents.open(str(source))
    documents.change(str(source), "x = 2\n")
    documents.close(str(source))

    assert [event for event, _ in seen] == ["open", "change", "close"]
    assert seen[0][1].version == 0
    assert seen[1][1].version == 1
    assert seen[2][1] is None
    assert documents.get(str(source)) is None
