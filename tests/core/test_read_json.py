import json
import os
import logging

import pytest

from candide.core.files import read_json

DEEP = "[" * 500_000


def _file(tmp_path, text):
    file = tmp_path / "x.json"
    file.write_text(text, encoding="utf-8")
    return file


def test_a_json_file_is_read(tmp_path):
    assert read_json(_file(tmp_path, '{"a": [1]}'), 100) == {"a": [1]}


def test_nothing_comes_back_for_a_missing_file_without_a_warning(tmp_path, caplog):
    assert read_json(tmp_path / "none.json", 100) is None
    assert not caplog.records


def test_a_file_over_the_limit_is_ignored_with_one_warning(tmp_path, caplog):
    assert read_json(_file(tmp_path, json.dumps(["x" * 200])), 100) is None
    assert [each.levelname for each in caplog.records] == ["WARNING"]


def test_broken_json_is_ignored_with_one_warning(tmp_path, caplog):
    assert read_json(_file(tmp_path, "{"), 100) is None
    assert [each.levelname for each in caplog.records] == ["WARNING"]


def test_deeply_nested_json_is_ignored_with_one_warning(tmp_path, caplog):
    assert read_json(_file(tmp_path, DEEP), 1_000_000) is None
    assert [each.levelname for each in caplog.records] == ["WARNING"]


def test_a_symlink_is_ignored_when_the_caller_forbids_one_and_read_otherwise(tmp_path, caplog):
    target = _file(tmp_path, "[1]")
    link = tmp_path / "link.json"
    link.symlink_to(target)

    assert read_json(link, 100, allow_symlink=False) is None
    assert read_json(link, 100) == [1]
    assert len(caplog.records) == 1


@pytest.mark.timeout(10)
@pytest.mark.skipif(os.name == "nt", reason="no fifo on Windows")
def test_a_fifo_is_ignored_with_one_warning_and_does_not_hang(tmp_path, caplog):
    fifo = tmp_path / "x.json"
    os.mkfifo(fifo)

    assert read_json(fifo, 100) is None
    assert [each.levelname for each in caplog.records] == ["WARNING"]



@pytest.fixture
def no_unix_open_flags(monkeypatch):
    """Windows has neither flag."""
    monkeypatch.delattr(os, "O_NONBLOCK", raising=False)
    monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)


def test_without_unix_open_flags_a_regular_file_still_reads(tmp_path, no_unix_open_flags):
    assert read_json(_file(tmp_path, '{"a": 1}'), 100, allow_symlink=False) == {"a": 1}


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="needs symlinks")
def test_without_unix_open_flags_a_symlink_is_still_refused(tmp_path, no_unix_open_flags, caplog):
    link = tmp_path / "link.json"
    link.symlink_to(_file(tmp_path, '{"a": 1}'))

    assert read_json(link, 100, allow_symlink=False) is None
    assert [each.levelname for each in caplog.records] == ["WARNING"]
