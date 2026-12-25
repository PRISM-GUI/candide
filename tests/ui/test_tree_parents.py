"""Every tree that opens or shows a row by itself tells what holds a row: without it PRISM looks for one from the top,
and gives up after 4096."""

import prism
import pytest

from candide.core.outline import headings, outline
from candide.core.vcd import Signal, Waves
from candide.plugins.changed_files import PullFile
from candide.plugins.pytest_model import Test
from candide.ui.outline_window import OutlineSource
from candide.ui.pull_review_view import ReviewFiles
from candide.ui.tests_view import TestsTree
from candide.ui.waves_tab import SignalTree

FILES, IN_ONE = 100, 60


def _outline():
    tree = OutlineSource()
    tree.show("a.md", outline(headings("a.md", "".join(f"# {n}\n" + "".join(f"## {n}.{i}\n" for i in range(IN_ONE)) for n in range(FILES)))))
    return tree


def _tests():
    tree = TestsTree()
    ids = [f"tests/test_{n}.py::TestA::test_{i}[{k}]" for n in range(FILES) for i in range(IN_ONE // 2) for k in range(2)]
    tree.show({id: Test(id, id.partition("::")[0]) for id in ids})
    return tree


def _signals():
    tree = SignalTree()
    tree.show(Waves(tuple(Signal(("top", f"unit{n}", f"part{i % 2}"), f"s{i}", 1, "bits", None) for n in range(FILES) for i in range(IN_ONE)), 0, 0))
    return tree


def _reviewed():
    tree = ReviewFiles()
    tree.show([PullFile(f"src/{n}/{i}.py", "new", "", ()) for n in range(FILES) for i in range(IN_ONE)] + [PullFile("a.py", "new", "", ())], {}, set())
    return tree


@pytest.mark.parametrize("make", [_outline, _tests, _signals, _reviewed])
def test_each_row_tells_what_holds_it_and_the_last_one_is_found(make):
    tree = make()
    left = [tree.root_at(i) for i in range(tree.root_count())]
    assert all(tree.parent(node) is None for node in left)
    held = []
    while left:
        node = left.pop()
        below = [tree.child_at(node, i) for i in range(tree.child_count(node))]
        assert all(tree.parent(child) == node for child in below)
        held += below
        left += below
    assert len(held) > 4096

    class Shown(prism.Model):
        rows = prism.tree_field(tree)

        def view(self, vb):
            vb.tree(self.rows)

    model = Shown()
    with prism.headless(model, timeout=20) as app:
        for node in (held[0], held[-1], held[len(held) // 2]):
            model.rows.reveal(node)
            app.wait_until(lambda: model.rows.selected == node, 5)
