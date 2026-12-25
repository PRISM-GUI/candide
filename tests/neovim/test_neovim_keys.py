import pytest

from candide.neovim.keys import for_neovim, kept, typed


@pytest.mark.parametrize("key, mode, given", [
    ("Esc", "i", "<Esc>"), ("Enter", "n", "<CR>"), ("Shift+Tab", "i", "<S-Tab>"), ("PgDown", "n", "<PageDown>"),
    ("Ctrl+D", "n", "<C-d>"), ("Ctrl+[", "i", "<C-[>"), ("Ctrl+Left", "n", "<C-Left>"), ("Ctrl+V", "n", "<C-v>"),
    ("Ctrl+V", "V", "<C-v>"), ("Ctrl+P", "c", "<C-p>"),
])
def test_neovims_keys(key, mode, given):
    assert for_neovim(key, mode) == given


@pytest.mark.parametrize("key, mode", [
    ("Ctrl+S", "n"), ("Ctrl+P", "n"), ("Ctrl+Shift+P", "n"), ("F12", "n"), ("Alt+Up", "n"), ("Ctrl+Space", "i"), ("Cmd+C", "n"),
    ("Ctrl+V", "i"), ("Ctrl+V", "c"), ("Ctrl++", "n"), ("Ctrl+Alt+K", "n"),
])
def test_candides_keys(key, mode):
    assert for_neovim(key, mode) is None


def test_a_key_the_user_gave_to_an_action_stays_the_actions():
    assert for_neovim("Ctrl+B", "n", kept(["Ctrl+B", ""])) is None
    assert for_neovim("Ctrl+K", "n", kept(["Ctrl+K Ctrl+S"])) is None


def test_text_that_looks_like_a_key_is_text():
    assert typed("a<Esc>") == "a<lt>Esc>"
