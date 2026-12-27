"""A folder of several Rust crates in the window: one line says which one is built, and the folder opens again with it."""

import json

import prism

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins.cargo_crates import keep_crate
from conftest import menu_items

ITEM = "Crate\u2026"
OFFER = "This folder has 2 Rust crates, each built alone: which one do you build?"
TWO_CRATES = {
    "a/Cargo.toml": '[package]\nname = "a"\nversion = "0.1.0"\nedition = "2021"\n',
    "a/src/main.rs": 'fn main() {\n    println!("a");\n}\n',
    "ex/x/Cargo.toml": '[package]\nname = "x"\nversion = "0.1.0"\nedition = "2021"\n',
    "ex/x/src/main.rs": 'fn main() {\n    println!("x");\n}\n',
}


def _two_crates(root):
    """A folder of two crates side by side, and no Cargo.toml at its top."""
    for name, text in TWO_CRATES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    Trust().trust(root)
    return root


def _kept(root, path):
    """The same, as it is once `path` was chosen."""
    (folder := root / ".candide").mkdir(exist_ok=True)
    keep_crate(folder, path)
    return root


def _items(window, menu):
    return [item["text"] for item in menu_items(window, menu)]


def test_the_offer_chooses_the_crate_and_the_folder_opens_again(tmp_path):
    window = build_window(open_workspace(_two_crates(tmp_path)))
    window.may_reopen = True
    try:
        with prism.headless(window, timeout=60) as app:
            window._post(lambda: window._offers.withdraw("welcome"))
            app.wait_until(lambda: window.of_text.value == OFFER, 20)
            assert window.of_yes.text == "Choose\u2026"
            window.of_yes.value += 1
            app.wait_until(lambda: window._quick.choices is not None, 20)
            assert [text for text, _act in window._quick.choices] == ["a", "ex/x"]
            window._post(lambda: window._quick.open_row(1))
            app.wait_until(lambda: window.reopening, 20)
        assert json.loads((tmp_path / ".candide/cargo.json").read_text(encoding="utf-8"))["crate"] == "ex/x/Cargo.toml"
    finally:
        window.close()


def test_a_window_that_cannot_open_again_yet_does_not_ask_the_same_twice(tmp_path):
    window = build_window(open_workspace(_two_crates(tmp_path)))
    window.may_reopen = True
    window.reopen = lambda: False  # a file is not saved, say
    try:
        with prism.headless(window, timeout=60) as app:
            window._post(lambda: window._offers.withdraw("welcome"))
            app.wait_until(lambda: window.of_text.value == OFFER, 20)
            window._post(lambda: window._crates._use("ex/x/Cargo.toml"))
            app.wait_until(lambda: "reopen" in window._offers._waiting, 20)
            looked = []
            window._post(lambda: looked.append(window._crates.files_changed()))
            app.wait_until(lambda: looked, 5)
            assert "crate" not in window._offers._waiting
    finally:
        window.close()


def test_a_folder_that_builds_nothing_offers_the_crate_in_the_build_menu(tmp_path):
    window = build_window(open_workspace(_two_crates(tmp_path)))
    try:
        with prism.headless(window, timeout=60) as app:
            app.wait_until(lambda: ITEM in _items(window, "build_menu"), 20)
            assert _items(window, "build_menu") == [ITEM]
            assert next(info for info in window.core.commands.list() if info.name == "window.choose_crate").mutating
    finally:
        window.close()


def test_a_crate_that_is_chosen_is_offered_no_more(tmp_path):
    window = build_window(open_workspace(_kept(_two_crates(tmp_path), "ex/x/Cargo.toml")))
    try:
        with prism.headless(window, timeout=60) as app:
            app.wait_until(lambda: ITEM in _items(window, "build_menu"), 20)
            assert not (window.of_there.value and window.of_text.value == OFFER)
    finally:
        window.close()
