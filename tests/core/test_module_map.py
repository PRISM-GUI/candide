"""A folder's view of what uses what: nodes and weighted links."""

import time

import pytest

from candide.core.module_map import FolderView, Node, dependency_order, folder_view, normalize_folder, way_in, without_outside


def test_normalize_folder_strips_slashes_and_dots():
    assert normalize_folder("src/") == "src"
    assert normalize_folder("./src") == "src"
    assert normalize_folder("/src/") == "src"
    assert normalize_folder("src\\a") == "src/a"
    assert normalize_folder("") == ""
    assert normalize_folder("src") == "src"
    assert normalize_folder(".") == ""
    assert normalize_folder("./") == ""

FILES = [
    "src/c/ui/a.py",
    "src/c/ui/b.py",
    "src/c/core/x.py",
    "src/c/core/y.py",
    "tests/t.py",
    "README.md",
]


def test_root_view_lists_children_without_links():
    v = folder_view([], FILES, "")
    assert v.folder == ""
    assert v.nodes == (
        Node("src", "folder", 4),
        Node("tests", "folder", 1),
        Node("README.md", "file", 1),
    )
    assert v.links == ()


def test_view_from_a_folder_maps_inside_and_outside_ends():
    uses = [
        ("src/c/ui/a.py", "src/c/core/x.py"),
        ("tests/t.py", "src/c/ui/b.py"),
    ]
    v = folder_view(uses, FILES, "src/c/ui")
    assert v.nodes == (
        Node("src/c/ui/a.py", "file", 1),
        Node("src/c/ui/b.py", "file", 1),
        Node("src/c/core", "outside", 2),
        Node("tests", "outside", 1),
    )
    assert v.links == ((0, 2, 1), (3, 1, 1))


def test_links_sum_per_node_pair():
    uses = [
        ("src/c/ui/a.py", "src/c/core/x.py"),
        ("src/c/ui/a.py", "src/c/core/x.py"),
        ("src/c/ui/a.py", "src/c/core/y.py"),
    ]
    v = folder_view(uses, FILES, "src/c")
    assert v.nodes == (
        Node("src/c/core", "folder", 2),
        Node("src/c/ui", "folder", 2),
    )
    assert v.links == ((1, 0, 3),)


def test_both_directions_are_kept():
    uses = [
        ("src/c/ui/a.py", "src/c/core/x.py"),
        ("src/c/core/x.py", "src/c/ui/a.py"),
    ]
    v = folder_view(uses, FILES, "src/c")
    assert v.links == ((0, 1, 1), (1, 0, 1))


def test_uses_inside_one_child_give_no_link():
    v = folder_view([("src/c/ui/a.py", "src/c/ui/b.py")], FILES, "src/c")
    assert v.nodes == (
        Node("src/c/core", "folder", 2),
        Node("src/c/ui", "folder", 2),
    )
    assert v.links == ()


def test_outside_node_appears_only_if_linked():
    v = folder_view([("src/c/ui/a.py", "src/c/core/x.py")], FILES, "src/c/ui")
    assert v.nodes == (
        Node("src/c/ui/a.py", "file", 1),
        Node("src/c/ui/b.py", "file", 1),
        Node("src/c/core", "outside", 2),
    )
    assert v.links == ((0, 2, 1),)


def test_an_outside_path_linked_twice_is_one_node():
    files = ["src/a.py", "src/b.py", "lib/x/y.py", "lib/z/w.py"]
    uses = [
        ("src/a.py", "lib/x/y.py"),
        ("src/b.py", "lib/z/w.py"),
    ]
    v = folder_view(uses, files, "src")
    assert v.nodes == (
        Node("src/a.py", "file", 1),
        Node("src/b.py", "file", 1),
        Node("lib", "outside", 2),
    )
    assert v.links == ((0, 2, 1), (1, 2, 1))


def test_a_folder_and_a_file_with_the_same_name_are_separate_nodes():
    files = ["src/a.py", "src/a/1.py", "src/a/2.py", "tests.py", "tests/t.py"]
    uses = [
        ("src/a/1.py", "src/a.py"),
        ("src/a.py", "src/a/1.py"),
        ("src/a/1.py", "tests/t.py"),
        ("src/a.py", "tests.py"),
    ]
    v = folder_view(uses, files, "src")
    assert v.nodes == (
        Node("src/a", "folder", 2),
        Node("src/a.py", "file", 1),
        Node("tests", "outside", 1),
        Node("tests.py", "outside", 1),
    )
    assert v.links == ((0, 1, 1), (0, 2, 1), (1, 0, 1), (1, 3, 1))


def test_outside_end_may_be_a_file():
    v = folder_view([("src/c/ui/a.py", "README.md")], FILES, "src/c/ui")
    assert v.nodes == (
        Node("src/c/ui/a.py", "file", 1),
        Node("src/c/ui/b.py", "file", 1),
        Node("README.md", "outside", 1),
    )
    assert v.links == ((0, 2, 1),)


def test_uses_between_two_outside_ends_are_ignored():
    v = folder_view([("tests/t.py", "README.md")], FILES, "src/c/ui")
    assert v.nodes == (
        Node("src/c/ui/a.py", "file", 1),
        Node("src/c/ui/b.py", "file", 1),
    )
    assert v.links == ()


def test_cap_folds_least_linked_children_into_more():
    files = ["s/a/1.py", "s/b/2.py", "s/c/3.py"]
    uses = [
        ("s/a/1.py", "s/b/2.py"),
        ("s/a/1.py", "s/b/2.py"),
        ("s/c/3.py", "s/b/2.py"),
    ]
    v = folder_view(uses, files, "s", cap=2)
    assert v.nodes == (
        Node("s/a", "folder", 1),
        Node("s/b", "folder", 1),
        Node("s", "more", 1, ("s/c",)),
    )
    assert v.links == ((0, 1, 2), (2, 1, 1))


def test_cap_tie_breaks_by_name_and_drops_folded_internal_links():
    files = ["t/a/1.py", "t/b/2.py", "t/c/3.py", "t/d/4.py"]
    uses = [
        ("t/a/1.py", "t/b/2.py"),
        ("t/c/3.py", "t/d/4.py"),
    ]
    v = folder_view(uses, files, "t", cap=2)
    assert v.nodes == (
        Node("t/a", "folder", 1),
        Node("t/b", "folder", 1),
        Node("t", "more", 2, ("t/c", "t/d")),
    )
    assert v.links == ((0, 1, 1),)


def test_cap_sums_folded_links_per_other_end():
    files = ["u/a/1.py", "u/b/2.py", "u/c/3.py", "u/d/4.py"]
    uses = [
        ("u/b/2.py", "u/a/1.py"),
        ("u/c/3.py", "u/a/1.py"),
        ("u/d/4.py", "u/a/1.py"),
    ]
    v = folder_view(uses, files, "u", cap=2)
    assert v.nodes == (
        Node("u/a", "folder", 1),
        Node("u/b", "folder", 1),
        Node("u", "more", 2, ("u/c", "u/d")),
    )
    assert v.links == ((1, 0, 1), (2, 0, 2))


def test_order_children_outside_more():
    files = ["w/a/1.py", "w/b/2.py", "w/c/3.py", "w/z.py", "out/1.py"]
    uses = [
        ("w/a/1.py", "out/1.py"),
        ("w/b/2.py", "w/c/3.py"),
        ("w/z.py", "w/a/1.py"),
        ("w/c/3.py", "w/b/2.py"),
    ]
    v = folder_view(uses, files, "w", cap=2)
    assert v.nodes == (
        Node("w/a", "folder", 1),
        Node("w/b", "folder", 1),
        Node("out", "outside", 1),
        Node("w", "more", 2, ("w/c", "w/z.py")),
    )
    assert v.links == ((0, 2, 1), (1, 3, 1), (3, 0, 1), (3, 1, 1))


def test_a_use_to_a_file_that_is_gone_is_skipped():
    v = folder_view([("a/kept.py", "a/gone.py")], ["a/kept.py"], "a")
    assert v.nodes == (Node("a/kept.py", "file", 1),)
    assert v.links == ()


def test_a_use_from_a_file_that_is_gone_is_skipped():
    v = folder_view([("a/gone.py", "a/kept.py")], ["a/kept.py"], "a")
    assert v.nodes == (Node("a/kept.py", "file", 1),)
    assert v.links == ()


def test_a_gone_child_with_no_files_left_under_it_is_skipped():
    v = folder_view([("a/kept.py", "a/sub/gone.py")], ["a/kept.py"], "a")
    assert v.nodes == (Node("a/kept.py", "file", 1),)
    assert v.links == ()


def test_a_gone_file_under_a_child_that_is_kept_is_skipped():
    v = folder_view([("a/kept.py", "a/sub/gone.py")], ["a/kept.py", "a/sub/other.py"], "a")
    assert v.nodes == (Node("a/sub", "folder", 1), Node("a/kept.py", "file", 1))
    assert v.links == ()


def test_the_view_stays_fast_on_a_wide_root():
    files = [f"d{i}/f{j}.py" for i in range(2000) for j in range(5)]
    started = time.process_time()
    folder_view([], files, "")
    assert time.process_time() - started < 0.2


def _back(order, links):
    place = {node: position for position, node in enumerate(order)}
    return {(a, b) for a, b, _weight in links if place[a] > place[b]}


def test_what_uses_the_others_comes_first():
    links = [(2, 0, 1), (0, 1, 5), (2, 1, 1)]
    assert _back(dependency_order(4, links), links) == set()


def test_a_circle_is_cut_at_its_light_link():
    links = [(0, 1, 9), (1, 2, 9), (2, 0, 1)]
    assert dependency_order(3, links) == [0, 1, 2]
    assert _back(dependency_order(3, [(0, 1, 1), (1, 0, 9)]), [(0, 1, 1), (1, 0, 9)]) == {(0, 1)}


def test_a_link_that_goes_back_is_always_in_a_circle():
    """0 <-> 1 -> 2 -> 3 <-> 4: node 2 is in no circle, whatever its weight."""
    links = [(0, 1, 1), (1, 0, 1), (1, 2, 1), (2, 3, 50), (3, 4, 1), (4, 3, 1)]
    back = _back(dependency_order(5, links), links)
    assert len(back) == 2 and all({a, b} in ({0, 1}, {3, 4}) for a, b in back)


def test_what_is_outside_the_folder_can_be_left_out():
    view = FolderView(
        "src", (Node("src/a", "folder", 2), Node("tests", "outside", 3), Node("src/b.py", "file", 1)), ((0, 2, 4), (1, 0, 7))
    )
    assert without_outside(view) == FolderView("src", (view.nodes[0], view.nodes[2]), ((0, 1, 4),))


@pytest.mark.parametrize("files, inner", [
    (["src/app/a.py", "tests/test_a.py", "setup.py"], "src"),
    (["src/a.py", "lib/b.py"], None),
    (["src/a.py", "main.py"], None),
    (["main.py", "tests/test_a.py"], None),  # a file: there is nothing to go into
    (["tests/test_a.py"], None),
    ([], None),
])  # fmt: skip
def test_where_the_code_of_a_project_is(files, inner):
    assert way_in(folder_view([], files, "")) == inner
