"""With a real Neovim: the two texts, the caret, the modes and the commands."""

import random
import time

import pytest

from neovim_help import PlainWindow, needs_nvim

pytestmark = [needs_nvim, pytest.mark.timeout(60)]


@pytest.fixture
def window(tmp_path):
    made = []

    def start(**texts):
        made.append(PlainWindow(tmp_path, **texts).start())
        first = next(iter(texts), None)
        if first is not None:
            made[-1].session.show(first.replace("_", "."))
        made[-1].settle()
        return made[-1]

    yield start
    for each in made:
        each.client.close()


def test_words_counts_macros_and_the_dot(window):
    w = window(a_py="one two\nthree four\nfive six\n")
    w.type("wciwTWO", "[Esc]")
    assert w.texts["a.py"] == "one TWO\nthree four\nfive six\n" and w.places["a.py"] == ((0, 6), (0, 6))
    w.type("j.")
    assert w.texts["a.py"] == "one TWO\nthree TWO\nfive six\n"
    w.type("gg02x", "qaA!", "[Esc]", "jq", "2@a")
    assert w.texts["a.py"] == "e TWO!\nthree TWO!\nfive six!\n"
    w.type("uuu", "[Ctrl+R]")
    assert w.same("a.py")


def test_all_deleted_then_put_back(window):
    w = window(a_py="one\ntwo\n")
    w.type("ggdG")
    assert w.texts["a.py"] == "\n"
    w.type("p", "ggdd", "u")
    assert w.same("a.py") and w.texts["a.py"] == "\none\ntwo\n"
    w.type("Go", "last")
    assert w.texts["a.py"] == "\none\ntwo\nlast\n" and w.mode_name == "INSERT"


def test_what_is_selected(window):
    w = window(a_py="ab é cd\nsecond\nthird\n")
    w.type("wv")
    assert w.places["a.py"] == ((0, 3), (0, 5)) and w.mode_name == "VISUAL"  # é, two bytes
    w.type("w")
    assert w.places["a.py"] == ((0, 3), (0, 7))
    w.type("b", "b")
    assert w.places["a.py"] == ((0, 5), (0, 0))  # backwards, the first character with it
    w.type("[Esc]", "jV")
    assert w.places["a.py"] == ((1, 0), (1, 6)) and w.mode_name == "VISUAL LINE"
    w.type("k")
    assert w.places["a.py"] == ((1, 6), (0, 0))
    w.type("[Esc]", "gg", "[Ctrl+V]", "jl")
    assert w.blocks["a.py"] == (((0, 0), (0, 2)), ((1, 0), (1, 2))) and w.mode_name == "VISUAL BLOCK"
    w.type("d")
    assert w.texts["a.py"] == " é cd\ncond\nthird\n" and w.blocks["a.py"] == ()


def test_a_change_made_outside_reaches_neovim_and_comes_not_back(window):
    w = window(a_py="one\ntwo\n")
    w.type("A", " mine")
    w.change("a.py", (0, 0), (0, 0), "# agent\nzero ")
    w.settle()
    assert w.texts["a.py"] == "# agent\nzero one mine\ntwo\n" and w.same("a.py")
    w.type("!", "[Esc]")
    assert w.texts["a.py"] == "# agent\nzero one mine!\ntwo\n"


def test_both_change_at_the_same_time(window):
    w = window(a_py="one\ntwo\nthree\n")
    w.session.key("text", "x")
    w.change("a.py", (2, 0), (2, 0), "the ")
    w.settle()
    assert w.texts["a.py"] == "ne\ntwo\nthe three\n" and w.same("a.py")
    w.session.key("text", "xx")
    w.change("a.py", (0, 0), (0, 2), "document")
    w.settle()
    assert w.same("a.py")


def test_many_changes_from_both_sides(window):
    chance = random.Random(3)
    w = window(a_py="one two\nthree é four\nfive six\n")
    keys = ["dd", "p", "yyP", "x", "J", "u", "o", "é[", "A", "abc", "~", ">>", "ggdG", "3p", "gUU", "cw", ":%s/e/xx/ge\r", ".", "@:"]
    for _ in range(150):
        if chance.random() < 0.7:
            w.session.key("text", chance.choice(keys))
            if chance.random() < 0.6:
                w.session.key("key", "Esc")
        else:
            lines = w.texts["a.py"].split("\n")
            first = chance.randrange(len(lines))
            w.change("a.py", (first, 0), (first, len(lines[first].encode())), chance.choice(["", "new", "a\nb", "é"]))
        if chance.random() < 0.3:
            w.settle()
    w.settle()
    w.type("[Esc]", "[Esc]")
    assert w.same("a.py") and w.why_lost is None


def test_a_neovim_with_another_text_gets_the_documents_again(window):
    w = window(a_py="one\ntwo\n")
    w.session._mirrors["a.py"].lines.append("a line it does not have")
    w.type("x")
    assert w.same("a.py")
    w.session._mirrors["a.py"].lines[0] = "as long, other words"
    w.type(":w", "[Enter]")
    assert w.same("a.py") and w.saved


def test_the_mouse_places_the_caret_and_selects(window):
    w = window(a_py="one two\nthree\n")
    w.places["a.py"] = ((0, 4), (0, 4))
    w.session.caret_moved("a.py")
    w.type("x")
    assert w.texts["a.py"] == "one wo\nthree\n"
    w.type("i")
    w.places["a.py"] = ((0, 1), (1, 2))
    w.session.caret_moved("a.py")
    w.settle()
    assert w.mode_name == "VISUAL" and w.places["a.py"] == ((0, 1), (1, 2))
    w.type("d")
    assert w.texts["a.py"] == "oree\n"
    w.places["a.py"] = ((0, 3), (0, 1))
    w.session.caret_moved("a.py")
    w.settle()
    assert w.places["a.py"] == ((0, 3), (0, 1))
    w.places["a.py"] = ((0, 0), (0, 0))
    w.session.caret_moved("a.py")
    w.type("x")
    assert w.texts["a.py"] == "ree\n" and w.mode_name == "NORMAL"


def test_a_key_typed_right_after_a_click_acts_there(window):
    w = window(a_py="one\ntwo\n")
    w.places["a.py"] = ((1, 1), (1, 1))
    w.session.caret_moved("a.py")
    w.session.key("text", "x")
    w.settle()
    assert w.texts["a.py"] == "one\nto\n"


def test_neovim_waiting_for_a_key_gets_it(window):
    w = window(a_py="one two\nthree\n")
    w.type("f")
    w.places["a.py"] = ((1, 0), (1, 0))
    w.session.caret_moved("a.py")
    w.type("t", "x")
    assert len(w.texts["a.py"]) == len("one two\nthree\n") - 1


def test_the_commands_of_files_are_candides(window, tmp_path):
    w = window(a_py="one\n", b_py="bee\n")
    (tmp_path / "a.py").write_text("on the disk\n")
    (tmp_path / "c.py").write_text("sea\n")
    w.type("x:w", "[Enter]")
    assert w.saved == [("a.py", "ne\n")] and (tmp_path / "a.py").read_text() == "on the disk\n"
    w.type(":q", "[Enter]")
    assert w.closed == ["a.py"]
    w.type(":wq", "[Enter]")
    w.type("ZZ")
    assert w.closed == ["a.py"] * 3 and len(w.saved) == 2
    w.type(":e c.py", "[Enter]")
    assert w.opened == [(str(tmp_path / "c.py"), (0, 0))]
    w.type(":e!", "[Enter]")
    assert w.texts["a.py"] == "on the disk\n" and w.same("a.py")
    w.type("x")
    assert w.texts["a.py"] == "n the disk\n"
    w.type("$")
    w.session.show("b.py")
    w.settle()
    w.type("x", ":e a.py", "[Enter]")
    assert w.places["a.py"][1] == (0, 9)
    assert w.texts["b.py"] == "ee\n" and w.opened[-1] == (str(tmp_path / "a.py"), (0, 9))
    w.type(":wa", "[Enter]")
    assert {path for path, _text in w.saved[2:]} == {"a.py", "b.py"}


@pytest.mark.parametrize("command", [(":e b.py", "[Enter]"), ("gf",)])
def test_keys_typed_right_after_a_command_that_shows_another_file_are_for_that_file(window, tmp_path, command):
    """Neovim gets them while Candide takes its time to show it."""
    w = window(a_py="b.py\n")
    (tmp_path / "b.py").write_text("bee\nsea\n")

    def opens(path, _at):
        w.settle()
        w.texts["b.py"], w.places["b.py"] = "bee\nsea\n", ((0, 0), (0, 0))
        time.sleep(0.5)
        w.session.show("b.py")

    w.open = opens
    w.type(*command[:-1])
    for key in (command[-1], "x", "j", "x"):
        named = key.startswith("[")
        w.session.key(*(("key", key[1:-1]) if named else ("text", key)))
    w.until(lambda: w.texts.get("b.py") == "ee\nea\n")
    w.settle()
    assert w.texts["a.py"] == "b.py\n" and w.same("a.py") and w.same("b.py")


def test_keys_wait_for_a_neovim_that_is_slow(window):
    w = window(a_py="one\n", b_py="bee\n")
    w.client.request("nvim_exec_lua", "vim.wait(800, function() return false end, 800, true)", [])
    w.session.show("b.py")
    w.session.key("text", "x")
    w.until(lambda: w.texts["b.py"] == "ee\n")
    w.settle()
    assert w.texts["a.py"] == "one\n" and w.same("a.py") and w.same("b.py")


def test_a_neovim_that_waits_for_a_letter_leaves_the_file_without_it(window):
    w = window(a_py="one\n", b_py="bee\n")
    w.type("r")
    w.session.show("b.py")
    w.session.key("text", "x")
    w.until(lambda: w.texts["b.py"] == "ee\n")
    w.settle()
    assert w.texts["a.py"] == "one\n" and w.same("a.py")


def test_a_closed_file_opens_again(window):
    w = window(a_py="one\n", b_py="bee\n")
    w.session.show("b.py")
    w.session.forget(["b.py"])
    w.texts["a.py"] = "changed\n"
    w.session.show("a.py")
    w.settle()
    w.type("x")
    assert w.texts["a.py"] == "hanged\n" and w.same("a.py")
    w.session.show(None)
    w.session.forget([])
    w.settle()
    assert w.client.process.poll() is None


def test_other_windows_and_the_help_do_not_stay(window):
    w = window(a_py="one two\n")
    for command in ("sp", "vs", "help", "tabnew", "only", "copen"):
        w.type(f":{command}", "[Enter]")
    w.type("[Ctrl+W]", "w", "x")
    assert w.texts["a.py"] == "ne two\n" and any("not shown" in said for said in w.said) and w.closed == []


def test_the_command_line_and_messages(window):
    w = window(a_py="one\n")
    w.type(":s/one")
    assert w.command == ":s/one\u258f" and w.mode_name == "COMMAND"
    w.type("[Left]", "é")
    assert w.command == ":s/oné\u258fe"
    w.type("[Esc]")
    assert w.command is None and w.mode_name == "NORMAL"
    w.type(":nosuch", "[Enter]")
    assert "E492" in w.said[-1]
    w.type("qa")
    assert w.mode_name == "NORMAL recording @a"
    w.type("q")
    assert w.mode_name == "NORMAL"


def test_what_a_search_found_is_lit_until_it_is_told_not_to(window):
    w = window(a_py="one é one\nOne\ntwo\n")
    w.type("/on")
    assert w.lit["a.py"] == [(0, 0, 2), (0, 7, 9)]
    w.type("e", "[Enter]")
    assert w.lit["a.py"] == [(0, 0, 3), (0, 7, 10)] and w.places["a.py"][1] == (0, 7)
    w.type("O", "one", "[Esc]")
    assert w.lit["a.py"] == [(0, 0, 3), (1, 0, 3), (1, 7, 10)]
    w.type(":noh", "[Enter]")
    assert w.lit["a.py"] == []
    w.type("n")
    assert w.lit["a.py"]
    w.type(":set ignorecase", "[Enter]")
    w.type("x")
    assert (2, 0, 3) in w.lit["a.py"]
    w.type("/[", "[Esc]")
    assert w.why_lost is None


def test_what_a_substitution_would_do_shows_while_it_is_typed(window):
    w = window(a_py="one one\ntwo\none/1\n")
    w.type(":%s/one")
    assert w.lit["a.py"] == [(0, 0, 3), (0, 4, 7), (2, 0, 3)] and w.would_be["a.py"] == []
    w.type("/1&/")
    assert w.would_be["a.py"] == [(0, "1one one"), (2, "1one/1")]
    w.type("g")
    assert w.would_be["a.py"] == [(0, "1one 1one"), (2, "1one/1")] and w.texts["a.py"] == "one one\ntwo\none/1\n"
    w.type("[Esc]")
    assert w.lit["a.py"] == [] and w.would_be["a.py"] == []
    w.type(":s#one/1#x#")
    assert w.lit["a.py"] == []
    w.type("[Esc]", ":%s/one/\\=nosuch()/")
    assert w.would_be["a.py"] == [] and w.said == []
    w.type("[Esc]", ":%s/one/1/g", "[Enter]")
    assert w.texts["a.py"] == "1 1\ntwo\n1/1\n" and w.would_be["a.py"] == []


def test_neovims_own_completions_are_offered(window):
    w = window(a_py="alpha alps\nbeta\n")
    w.type("o", "al", "[Ctrl+N]")
    assert w.offered[0] == ["alpha", "alps"] and w.texts["a.py"].split("\n")[1] == w.offered[0][w.offered[1]]
    chosen = w.offered[1]
    w.type("[Ctrl+N]")
    assert w.offered[1] != chosen
    w.type(" ")
    assert w.offered == ([], -1)
    w.type("[Esc]", ":set wildmode=full", "[Enter]", ":co", "[Tab]")
    assert "[" in w.command and w.command.startswith(":co")
    w.type("[Esc]")
    assert w.command is None


def test_another_name_is_written_by_candide_and_the_file_shown_stays(window, tmp_path):
    w = window(a_py="one\ntwo\nthree\n")
    w.type(":w other.py", "[Enter]", ":1,2w! part.py", "[Enter]", ":saveas new.py", "[Enter]", "x")
    assert w.written[:2] == [(str(tmp_path / "other.py"), "one\ntwo\nthree\n", False), (str(tmp_path / "part.py"), "one\ntwo\n", True)]
    assert list(tmp_path.iterdir()) == [] and w.texts["a.py"] == "ne\ntwo\nthree\n" and w.same("a.py")
    w.type(":w", "[Enter]")
    assert w.saved[-1][0] == "a.py"


def test_there_is_one_history(window):
    w = window(a_py="one\ntwo\n")
    w.type("x")
    w.change("a.py", (1, 0), (1, 3), "agent")
    w.settle()
    w.type("A", "!", "[Esc]")
    texts = [w.texts["a.py"]]
    for step in ("undo", "undo", "undo", "undo", "redo"):
        w.session.step_history(step)
        w.settle()
        texts.append(w.texts["a.py"])
    assert texts == ["ne!\nagent\n", "ne\nagent\n", "ne\ntwo\n", "one\ntwo\n", "one\ntwo\n", "ne\ntwo\n"]
    assert w.said == ["Nothing to undo"]


def test_a_file_only_read_is_not_changed(window):
    w = window(library_py="one two\n")
    w.type("wdw")
    assert w.texts["library.py"] == "one two\n" and w.places["library.py"][1] == (0, 4) and "E21" in w.said[-1]


def test_a_paste_goes_where_neovim_is(window):
    w = window(a_py="one\n")
    w.type("A")
    assert not w.session.key("key", "Ctrl+V")
    assert w.session.key("paste", "\nx <Esc>\ny")
    w.type("!")
    assert w.texts["a.py"] == "one\nx <Esc>\ny!\n"


def test_words_typed_ask_for_completions(window):
    w = window(a_py="one\n")
    w.type("A")
    assert w.completed == []
    w.type("n")
    assert w.completed == ["a.py"]
    w.type(" ")
    assert w.completed == ["a.py"]
    w.type(".")  # the window looks whether a member's name follows
    assert w.completed == ["a.py"] * 2


def test_the_lines_in_sight_are_the_same(window):
    w = window(a_py="".join(f"line {n}\n" for n in range(300)))
    w.sight = (0, 20)
    w.type("L")
    assert w.places["a.py"][1][0] == 19
    w.type("[Ctrl+F]")
    assert w.tops and w.tops[-1] == w.session._view[0] and w.tops[-1] <= w.places["a.py"][1][0] < w.tops[-1] + 20
    w.sight = (w.places["a.py"][1][0] - 5, 20)  # the wheel
    w.type("H")
    assert w.places["a.py"][1][0] == w.sight[0]
    w.type("100G", "zt")
    assert w.tops[-1] == 99


def test_a_folder_is_the_projects_but_no_exrc_of_it_runs(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / ".nvim.lua").write_text("vim.g.caught = 1")
    w = PlainWindow(project, a_py="x\n")
    w.start("--cmd", "set exrc")
    code = "return {vim.fn.getcwd(), vim.g.caught or 0, vim.o.exrc, vim.o.modeline}"
    assert w.client.request("nvim_exec_lua", code, []).result(5)[0] == str(project.resolve())
    w.client.close()
