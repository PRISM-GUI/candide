"""What a kernel adds to a list of completions, and when it is asked."""

import concurrent.futures
import json

import pytest

from candide.ui.kernel_names import KernelNames


class _Session:
    alive, busy, gave = True, False, 0

    def __init__(self):
        self.asked = []

    def complete(self, code, at):
        self.asked.append((code, at, concurrent.futures.Future()))
        return self.asked[-1][2]

    def answer(self, *names, start=0, kinds=None):
        code, at, future = self.asked[-1]
        future.set_result(json.dumps({"names": names, "types": kinds or [None] * len(names), "start": start, "end": at}))


class _Document:
    refreshed = 0

    def refresh_completion(self):
        self.refreshed += 1


@pytest.fixture
def kernel():
    return _Session()


@pytest.fixture
def listed(kernel):
    names, document = KernelNames(lambda act: act()), _Document()

    def listed(code, known=()):
        return [item[0] for item in names.with_those_of(kernel, [(each, each) for each in known], document, code, 0, len(code.encode()))]

    listed.document = document
    return listed


def test_its_names_come_after_the_others_once_it_answers(kernel, listed):
    assert listed("é.pr", ["print"]) == ["print"]
    kernel.answer("é.price", "é.print")
    assert listed.document.refreshed == 1
    assert listed("é.pr", ["print"]) == ["print", "price"]
    assert len(kernel.asked) == 1 and kernel.asked[0][1] == 4


def test_typed_on_while_it_thinks_it_is_asked_once_more_and_no_more(kernel, listed):
    for code in ("p", "pr", "pri"):
        assert listed(code) == []
    assert len(kernel.asked) == 1
    kernel.answer("print", "price", "p")
    assert listed.document.refreshed == 1
    assert listed("pri") == []
    kernel.answer("price")
    assert listed("pri") == ["price"] and [code for code, _at, _future in kernel.asked] == ["p", "pri"]


def test_it_is_not_asked_while_it_runs_and_again_after_a_refusal(kernel, listed):
    """It refuses while it answers another question, as that of the Variables panel after a run."""
    kernel.busy = True
    assert listed("p") == [] and kernel.asked == []
    kernel.busy = False
    listed("p")
    kernel.asked[0][2].set_exception(RuntimeError("the kernel is busy"))
    assert listed.document.refreshed == 0  # or it would be asked without end
    assert listed("p") == [] and len(kernel.asked) == 2
    kernel.answer("price")
    assert listed("p") == ["price"] and len(kernel.asked) == 2
    kernel.gave += 1  # a cell has run
    listed("p")
    assert len(kernel.asked) == 3


def test_commands_and_files_are_listed_where_they_are_meant(kernel, listed):
    said = ["price", "%pwd", "pictures/"]
    listed("p")
    kernel.answer(*said, kinds=["instance", "magic", "path"])
    assert listed("p") == ["price"]
    listed('open("p')
    kernel.answer(*said, start=6, kinds=["instance", "magic", "path"])
    assert listed('open("p') == ["price", "pictures/"]
