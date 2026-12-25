"""One changed cell of a notebook in git's index or taken back, every other byte as it was."""

import json
import random

import pytest

from candide.core import notebook as nb
from candide.plugins.git import DISCARD, STAGE, UNSTAGE, Git
from candide.plugins.git_patch import after, between, parse
from candide.plugins.notebook_parts import cell_diff
from git_help import commit, git, made


def _cell(source, id=None, kind="code", out=None, **metadata):
    ran = {"execution_count": 1 if out else None, "outputs": [{"name": "stdout", "output_type": "stream", "text": [out]}] if out else []}
    cell = {"cell_type": kind, "metadata": metadata, "source": nb.lines_of(source), **({"id": id} if id else {}), **(ran if kind == "code" else {})}
    return dict(sorted(cell.items()))


def _text(*cells, style=nb.Style(), minor=5, **metadata):
    return nb.write(nb.Notebook({"cells": list(cells), "metadata": metadata, "nbformat": 4, "nbformat_minor": minor}, style)).decode()


OLD = [_cell("# Title", "t", "markdown"), _cell("a = 1\nb", "a", out="1\n"), _cell("c", "c"), _cell("d", "d")]


def _sources(text):
    return [nb.source_of(cell) for cell in json.loads(text)["cells"]]


def _heads(diff):
    return [diff.text.split("\n")[line] for line in diff.places]


def test_how_the_changes_read():
    new = [OLD[1] | {"outputs": []}, _cell("new\n\nx", "n"), OLD[2] | {"source": ["c2"]}, OLD[0], _cell("d", "d", hide=True)]
    diff = cell_diff(_text(*OLD), _text(*new, kernelspec={"name": "x"}))
    assert diff.text.split("\n")[0] == "The notebook's kernel or settings changed: they go with the whole file."
    assert _heads(diff) == [
        "@@ Cell 1, its results changed @@", "@@ Cell 2, new @@", "@@ Cell 3 @@", "@@ Cell 4 (text), moved from 1 @@", "@@ Cell 5, its tags or settings changed @@",
    ]  # fmt: skip
    assert "\n a = 1\n b\n@@" in diff.text and "\n+new\n+\n+x\n@@" in diff.text and "\n-c\n+c2\n@@" in diff.text and "\n # Title\n@@" in diff.text
    gone = cell_diff(_text(*OLD), _text(OLD[0], *OLD[2:]))
    assert _heads(gone) == ["@@ Old cell 2, deleted @@"] and gone.text.endswith("\n-a = 1\n-b\n") and gone.said(0) == "the deletion of cell 2"


def test_the_text_of_a_cell_cannot_pass_for_a_change():
    diff = cell_diff(_text(*OLD), _text(_cell("@@ Cell 9 @@\r@@ x @@", "e", kind="a\n@@ b"), *OLD))
    assert _heads(diff) == ["@@ Cell 1 (other), new @@"] and diff.text.count("\n@@") == 0


@pytest.mark.parametrize("style", [
    nb.Style(), nb.Style(indent="    ", end=""), nb.Style(indent=None, end=""), nb.Style(indent=None, tight=True), nb.Style(escaped=True), nb.Style(newline="\r\n"),
])  # fmt: skip
def test_only_that_cell_changes_in_the_notebook_s_own_writing(style):
    old, new = [*OLD, _cell("é = 1", "e")], [_cell("# Another \U0001f600", "t", "markdown"), OLD[1], _cell("ü", "n"), OLD[2], _cell("é = 1", "e")]
    diff = cell_diff(_text(*old, style=style), _text(*new))
    results = [diff.with_one(at)[1] for at in range(len(diff.changes))]
    assert results == [_text(*cells, style=style) for cells in ([new[0], *old[1:]], [*old[:2], new[2], *old[2:]], [*old[:3], old[4]])]
    back = [diff.without_one(at)[1] for at in range(len(diff.changes))]
    assert back == [_text(*cells) for cells in ([old[0], *new[1:]], [*new[:2], *new[3:]], [*new[:4], old[3], new[4]])]


def test_what_is_written_by_hand_stays():
    """Two cells on a line, other spaces, a number and keys in an order that are not Jupyter's."""
    old = '{"nbformat": 4, "x": 1.50,\n "cells": [ {"source": "a", "cell_type": "code"},   {"source":"b","cell_type":"raw"}\n\n ], "nbformat_minor": 2 }'
    diff = cell_diff(old, old.replace('"a"', '"a2"').replace('"b"', '"b2"'))
    assert diff.with_one(1)[1] == old.replace('"b"', '"b2"') and diff.with_one(0)[1] == old.replace('"a"', '"a2"')


def test_a_moved_cell_goes_to_its_place_and_back():
    new = [OLD[1], OLD[2], _cell("# Title 2", "t", "markdown"), OLD[3] | {"source": ["d2"]}]
    diff = cell_diff(_text(*OLD), _text(*new))
    assert diff.with_one(0)[1] == _text(*new[:3], OLD[3]) and diff.without_one(0)[1] == _text(*OLD[:3], new[3])


def test_the_first_cell_and_the_last_one():
    some, none = _text(OLD[1]), _text()
    assert cell_diff(none, some).with_one(0)[1] == some and cell_diff(none, some).without_one(0)[1] == none
    assert cell_diff(some, none).with_one(0)[1] == none and cell_diff(some, none).without_one(0)[1] == some


def test_the_names_of_cells_follow_the_notebook():
    old, new = _text(_cell("a"), _cell("b"), minor=4), _text(_cell("a", "1"), _cell("b2", "2"), _cell("c", "3"))
    diff = cell_diff(old, new)
    assert _heads(diff) == ["@@ Cell 2 @@", "@@ Cell 3, new @@"] or _heads(diff)[-1] == "@@ Cell 3, new @@"
    assert '"id"' not in "".join(diff.with_one(at)[1] for at in range(len(diff.changes)))
    names = [cell["id"] for cell in json.loads(diff.without_one(0)[1])["cells"]]
    assert len(set(names)) == len(names)


def test_only_how_it_is_written_changed():
    diff = cell_diff(_text(*OLD), _text(*OLD, style=nb.Style(indent="  ")))
    assert diff.changes == () and diff.text == "Only how the file is written changed: that goes with the whole file.\n"


def test_one_change_after_the_other_gives_the_whole_whatever_they_are():
    dice = random.Random(5)
    for _ in range(150):
        old, new = ([_cell(dice.choice(["x", "y = 1", "y = 2", "z", ""]), name, out=dice.choice([None, "1"])) for name in dice.sample("abcdef", dice.randrange(6))] for _ in range(2))
        for one in ("with_one", "without_one"):
            texts, steps = (_text(*old), _text(*new)), 0
            while (diff := cell_diff(*texts)).changes:
                _, now = getattr(diff, one)(dice.randrange(len(diff.changes)))
                texts, steps = (now, texts[1]) if one == "with_one" else (texts[0], now), steps + 1
                assert steps <= 12
            assert _sources(texts[0]) == _sources(texts[1])


# Given to the real git


@pytest.fixture
def repo(tmp_path):
    return made(tmp_path, n_ipynb=_text(*OLD))


NEW = [OLD[0], OLD[1] | {"source": ["a = 2\n", "b"]}, OLD[2], OLD[3] | {"source": ["d2"]}, _cell("é", "e")]


def _act(root, act, at, path="n.ipynb"):
    repository = Git(root)
    raw = repository.raw_diff(path, act == UNSTAGE)
    ok, said = repository.apply_cell(act, path, raw, repository.changed_cells(path, act == UNSTAGE, raw), at)
    assert ok, said


def test_a_cell_is_staged_unstaged_and_discarded(repo):
    file, whole = repo / "n.ipynb", _text(*NEW)
    file.write_text(whole, newline="")
    _act(repo, STAGE, 1)
    assert git(repo, "show", ":n.ipynb") == _text(*OLD[:3], NEW[3]) and file.read_text() == whole
    _act(repo, STAGE, 1)
    assert git(repo, "show", ":n.ipynb") == _text(*OLD[:3], *NEW[3:])
    _act(repo, UNSTAGE, 0)
    assert git(repo, "show", ":n.ipynb") == _text(*OLD, NEW[4]) and file.read_text() == whole
    _act(repo, DISCARD, 0)
    assert file.read_text() == _text(*OLD[:3], *NEW[3:]) and git(repo, "show", ":n.ipynb") == _text(*OLD, NEW[4])


def test_a_file_that_ends_its_lines_otherwise_on_the_disk(repo):
    git(repo, "config", "core.autocrlf", "true")
    (repo / "n.ipynb").write_bytes(_text(*NEW).replace("\n", "\r\n").encode())
    _act(repo, STAGE, 0)
    assert git(repo, "show", ":n.ipynb") == _text(OLD[0], NEW[1], *OLD[2:])
    _act(repo, DISCARD, 0)
    assert (repo / "n.ipynb").read_bytes() == _text(*NEW[:3], OLD[3], NEW[4]).replace("\n", "\r\n").encode()


def test_a_notebook_in_a_folder_opened_alone_and_with_a_name_of_its_own(repo):
    (repo / "sub").mkdir()
    file = repo / "sub" / "é [1].ipynb"
    file.write_text(_text(*OLD, style=nb.Style(end="")), newline="")
    commit(repo, "one more")
    file.write_text(_text(*NEW, style=nb.Style(end="")), newline="")
    _act(repo / "sub", STAGE, 2, file.name)
    assert git(repo, "show", f":sub/{file.name}") == _text(*OLD, NEW[4], style=nb.Style(end=""))


def test_what_changed_meanwhile_is_not_staged(repo):
    (repo / "n.ipynb").write_text(_text(*NEW))
    repository = Git(repo)
    raw = repository.raw_diff("n.ipynb", False)
    cells = repository.changed_cells("n.ipynb", False, raw)
    (repo / "n.ipynb").write_text(_text(*NEW[:2]))
    assert repository.apply_cell(STAGE, "n.ipynb", raw, cells, 0) == (False, "n.ipynb changed meanwhile: look again")


def test_what_has_no_cells_to_choose(repo):
    repository = Git(repo)

    def cells(path):
        return repository.changed_cells(path, False, repository.raw_diff(path, False))

    (repo / "new.ipynb").write_text(_text(*OLD))
    (repo / "n.ipynb").write_text("{ no notebook")
    assert cells("new.ipynb") is None and cells("n.ipynb") is None
    (repo / "n.ipynb").unlink()
    assert cells("n.ipynb") is None


@pytest.mark.parametrize(("old", "new"), [
    (b"", b"a\n"), (b"a\n", b""), (b"a", b"a\n"), (b"a\nb", b"a\nc"), (b"\n\n\n\n\na\n", b"\n\n\n\n\n\na"), (b"1\n2\n3\n4\n5\n6\n7\n8\n9", b"1\n2\n3\n4\nx\n6\n7\n8\n9"),
])  # fmt: skip
def test_the_patch_from_one_text_to_another(repo, old, new):
    (repo / "n.ipynb").write_bytes(old)
    commit(repo, "it")
    patch = between(b"n.ipynb", old, new)
    assert after(old, parse(patch)) == new and between(b"n.ipynb", old, old) is None
    assert Git(repo)._apply(DISCARD, patch) == (True, "") and (repo / "n.ipynb").read_bytes() == new
    assert after(old, parse(Git(repo).raw_diff("n.ipynb", False))) == new
