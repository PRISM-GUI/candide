import pytest

from candide.core import syntax_download
from candide.core.syntax_download import DownloadError, download, parse_index, stale

INDEX = """<?xml version="1.0" encoding="UTF-8"?>
<language-definitions>
  <Definition name="Toy" url="https://kate-editor.org/syntax/toy.xml" version="3"/>
  <Definition name="Other" url="https://kate-editor.org/syntax/other.xml" version="7"/>
</language-definitions>
"""


def definition(name: str, version: int) -> bytes:
    return f'<language name="{name}" version="{version}"/>'.encode()


def fake_fetch(files: dict[str, bytes]):
    def fetch(url: str) -> bytes:
        if url not in files:
            raise DownloadError(f"no {url}")
        return files[url]

    return fetch


SITE_OTHER = "https://kate-editor.org/syntax/other.xml"
SITE = {
    syntax_download.INDEX_URL: INDEX.encode(),
    "https://kate-editor.org/syntax/toy.xml": definition("Toy", 3),
    "https://kate-editor.org/syntax/other.xml": definition("Other", 7),
}


def test_parse_index_gives_each_definition_its_url_and_version():
    assert parse_index(INDEX) == {
        "Toy": ("https://kate-editor.org/syntax/toy.xml", 3),
        "Other": ("https://kate-editor.org/syntax/other.xml", 7),
    }


def test_stale_lists_a_missing_file_and_an_older_one_but_not_a_current_one(tmp_path):
    index = parse_index(INDEX)
    (tmp_path / "toy.xml").write_bytes(definition("Toy", 2))
    assert stale(index, tmp_path) == ["Toy", "Other"]

    (tmp_path / "toy.xml").write_bytes(definition("Toy", 3))
    (tmp_path / "other.xml").write_bytes(definition("Other", 7))
    assert stale(index, tmp_path) == []


def test_download_writes_the_stale_files_and_counts_them(tmp_path):
    folder = tmp_path / "syntax"

    assert download(folder, fake_fetch(SITE)) == 2

    assert (folder / "toy.xml").read_bytes() == definition("Toy", 3)
    assert (folder / "other.xml").read_bytes() == definition("Other", 7)


def test_a_fetch_error_leaves_no_partial_file(tmp_path):
    folder = tmp_path / "syntax"
    site = {key: value for key, value in SITE.items() if key != SITE_OTHER}

    with pytest.raises(DownloadError):
        download(folder, fake_fetch(site))

    assert (folder / "toy.xml").exists()
    assert not (folder / "other.xml").exists()
    assert [path.name for path in folder.iterdir()] == ["toy.xml"]

