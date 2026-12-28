import io
from http.client import IncompleteRead
import urllib.request

import pytest

from candide.core import syntax_download
from candide.core.syntax_download import DownloadError, download, is_complete, parse_index, stale

INDEX_URL = syntax_download.INDEX_URL
SITE = "https://kate-editor.org/syntax/"
TWO = [("Toy", SITE + "toy.xml", 3), ("Other", SITE + "other.xml", 7)]


def definition(name: str, version: int) -> bytes:
    return f'<language name="{name}" version="{version}"/>'.encode()


def index_of(*entries) -> bytes:
    rows = "".join(
        f'  <Definition name="{name}" url="{url}" version="{version}"/>\n'
        for name, url, version in entries
    )
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<language-definitions>\n{rows}</language-definitions>\n'.encode()


def site_of(entries) -> dict:
    files = {INDEX_URL: index_of(*entries)}
    files.update({url: definition(name, version) for name, url, version in entries})
    return files


def fake_fetch(files: dict, calls: list | None = None):
    """Serves `files`; a value that is an exception (or a non-definition body) fails the way the
    network or the file does."""

    def fetch(url: str) -> bytes:
        if calls is not None:
            calls.append(url)
        body = files.get(url)
        if body is None:
            raise DownloadError(f"offline: {url}")
        if isinstance(body, BaseException):
            raise body
        return body

    return fetch


def test_parse_index_gives_each_definition_its_url_and_version():
    assert parse_index(index_of(*TWO).decode()) == {
        "Toy": (SITE + "toy.xml", 3),
        "Other": (SITE + "other.xml", 7),
    }


def test_stale_lists_a_missing_file_and_an_older_one_but_not_a_current_one(tmp_path):
    index = parse_index(index_of(*TWO).decode())
    (tmp_path / "toy.xml").write_bytes(definition("Toy", 2))
    assert stale(index, tmp_path) == ["Toy", "Other"]

    (tmp_path / "toy.xml").write_bytes(definition("Toy", 3))
    (tmp_path / "other.xml").write_bytes(definition("Other", 7))
    assert stale(index, tmp_path) == []


def test_download_writes_the_stale_files_and_counts_them(tmp_path):
    folder = tmp_path / "syntax"

    assert download(folder, fake_fetch(site_of(TWO))) == 2

    assert (folder / "toy.xml").read_bytes() == definition("Toy", 3)
    assert (folder / "other.xml").read_bytes() == definition("Other", 7)
    assert is_complete(folder)


def test_a_download_cut_short_is_known_until_the_rest_came(tmp_path):
    folder, files = tmp_path / "syntax", site_of(TWO)
    assert not is_complete(folder)
    download(folder, fake_fetch(files | {SITE + "other.xml": OSError("the network went away")}))
    assert (folder / "toy.xml").is_file() and not is_complete(folder)
    calls = []
    assert download(folder, fake_fetch(files, calls)) == 1 and calls == [INDEX_URL, SITE + "other.xml"]
    assert is_complete(folder)


def test_a_download_that_fails_after_a_whole_one_leaves_the_folder_not_complete(tmp_path):
    folder, files = tmp_path / "syntax", site_of(TWO)
    assert download(folder, fake_fetch(files)) == 2 and is_complete(folder)

    newer = [("Toy", SITE + "toy.xml", 4), ("Other", SITE + "other.xml", 8)]
    gone = {SITE + "toy.xml": OSError("the network went away"), SITE + "other.xml": OSError("the network went away")}
    with pytest.raises(DownloadError):
        download(folder, fake_fetch(site_of(newer) | gone))

    assert not is_complete(folder)


def test_unsafe_or_foreign_urls_are_never_fetched_or_written(tmp_path):
    entries = [
        ("Up", SITE + "..%5Cevil.xml", 1),
        ("Backslash", SITE + "..\\evil.xml", 1),
        ("Drive", "https://kate-editor.org/syntax/c:evil.xml", 1),
        ("Plain", "file:///tmp/plain.xml", 1),
        ("Good", SITE + "good.xml", 1),
    ]
    calls = []

    assert download(tmp_path / "syntax", fake_fetch(site_of(entries), calls)) == 1

    assert calls == [INDEX_URL, SITE + "good.xml"]
    assert sorted(path.name for path in (tmp_path / "syntax").glob("*.xml")) == ["good.xml"]
    assert [path.name for path in tmp_path.iterdir()] == ["syntax"]


def test_a_failing_file_is_skipped_and_the_rest_are_written(tmp_path):
    entries = [
        ("One", SITE + "one.xml", 1),
        ("Broken", SITE + "broken.xml", 1),
        ("Three", SITE + "three.xml", 1),
    ]
    files = site_of(entries) | {SITE + "broken.xml": OSError("connection reset")}

    assert download(tmp_path / "syntax", fake_fetch(files)) == 2

    assert sorted(path.name for path in (tmp_path / "syntax").iterdir()) == [
        "one.xml",
        "three.xml",
    ]


@pytest.mark.parametrize(
    "failure",
    [
        OSError("connection reset"),
        IncompleteRead(b"partial"),
        ValueError("bad body"),
        b"<html>an error page</html>",
        b"<html/>",
    ],
)
def test_when_no_definition_can_be_fetched_download_raises_and_writes_nothing(
    tmp_path, failure
):
    folder = tmp_path / "syntax"
    files = site_of(TWO) | {SITE + "toy.xml": failure, SITE + "other.xml": failure}

    with pytest.raises(DownloadError):
        download(folder, fake_fetch(files))

    assert list(folder.iterdir()) == []


def test_a_failed_index_fetch_is_a_download_error(tmp_path):
    with pytest.raises(DownloadError):
        download(tmp_path / "syntax", fake_fetch({INDEX_URL: OSError("no route")}))


def test_a_folder_that_cannot_be_created_is_a_download_error(tmp_path):
    blocker = tmp_path / "a-file"
    blocker.write_text("not a folder", encoding="utf-8")

    with pytest.raises(DownloadError):
        download(blocker / "syntax", fake_fetch(site_of(TWO)))


def test_a_failed_write_leaves_no_partial_file(tmp_path, monkeypatch):
    folder = tmp_path / "syntax"

    def disk_full(source, target):
        raise OSError("disk full")

    monkeypatch.setattr(syntax_download.os, "replace", disk_full)

    with pytest.raises(DownloadError):
        download(folder, fake_fetch(site_of(TWO)))

    assert list(folder.iterdir()) == []


def test_a_response_larger_than_the_cap_is_a_download_error(monkeypatch):
    monkeypatch.setattr(syntax_download, "_MAX_BYTES", 10)
    monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout: io.BytesIO(b"x" * 11))

    with pytest.raises(DownloadError):
        syntax_download.fetch_url(SITE + "toy.xml")


def test_a_response_at_the_cap_is_read_whole(monkeypatch):
    monkeypatch.setattr(syntax_download, "_MAX_BYTES", 10)
    monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout: io.BytesIO(b"x" * 10))

    assert syntax_download.fetch_url(SITE + "toy.xml") == b"x" * 10


def test_a_definition_older_than_the_index_says_is_not_written(tmp_path):
    files = site_of([("Toy", SITE + "toy.xml", 3)]) | {SITE + "toy.xml": definition("Toy", 2)}
    folder = tmp_path / "syntax"

    with pytest.raises(DownloadError):
        download(folder, fake_fetch(files))

    assert list(folder.iterdir()) == []
