"""The rules of the session, one message at a time, with a client that only notes what it is sent."""

from concurrent.futures import Future

import pytest

from candide.neovim.session import SCREEN_EVENTS, Session
from neovim_help import PlainWindow


class Client:
    def __init__(self):
        self.sent = []
        self.waiting = []

    def request(self, method, *arguments):
        name = arguments[0].removeprefix("return _candide.").removesuffix("(...)") if method == "nvim_exec_lua" else method
        self.sent.append((name, *(arguments[1] if method == "nvim_exec_lua" else arguments)))
        self.waiting.append(Future())
        return self.waiting[-1]

    def notify(self, method, *arguments):
        self.sent.append((method, *arguments))

    def take(self):
        sent, self.sent = self.sent, []
        return sent


@pytest.fixture
def w(tmp_path):
    window = PlainWindow(tmp_path, a_py="one\ntwo\n")
    window.client = Client()
    window.session = Session(window.client, window, window.calls.put)
    window.session.show("a.py")
    window.client.take()
    _answer(window)
    return window


def _answer(window):
    for future in window.client.waiting:
        future.set_result(None)
    window.client.waiting.clear()
    while not window.calls.empty():
        window.calls.get()()


def _lines(window, first, last, lines, count, own=False, generation=0):
    window.session.told("lines", ["a.py", generation, own, first, last, lines, count])


def test_neovims_change_is_made_once_and_nothing_goes_back(w):
    _lines(w, 0, 1, ["ONE"], 2)
    assert w.texts["a.py"] == "ONE\ntwo\n" and w.client.take() == []


def test_one_edit_at_a_time_and_the_rest_after_it(w):
    w.change("a.py", (0, 0), (0, 0), "x")
    assert w.client.take() == [("edit", "a.py", 0, 0, 0, 0, 0, 0, ["x"])]
    w.change("a.py", (1, 0), (1, 0), "y")
    assert w.client.take() == []
    _lines(w, 0, 1, ["xone"], 2, own=True)
    w.session.told("settled", ["a.py", 0, True])
    assert w.texts["a.py"] == "xone\nytwo\n" and w.client.take() == [("edit", "a.py", 0, 1, 1, 0, 1, 0, ["y"])]


def test_an_inserted_line_that_comes_back_as_neovims_answer_is_not_inserted_twice(w):
    w.change("a.py", (1, 0), (1, 0), "new\n")
    _lines(w, 1, 1, ["new"], 3, own=True)
    w.session.told("settled", ["a.py", 0, True])
    assert w.texts["a.py"] == "one\nnew\ntwo\n" and len(w.client.take()) == 1


def test_a_refused_edit_is_compared_again(w):
    w.change("a.py", (1, 0), (1, 3), "agent")
    _lines(w, 0, 0, ["typed"], 3)
    assert w.texts["a.py"] == "typed\none\nagent\n"
    w.session.told("settled", ["a.py", 0, False])
    assert w.client.take()[-1] == ("edit", "a.py", 0, 1, 2, 0, 2, 3, ["agent"])


def test_the_document_wins_on_the_same_line(w):
    w.change("a.py", (0, 0), (0, 3), "agent")
    _lines(w, 0, 1, ["on"], 2)
    w.session.told("settled", ["a.py", 0, False])
    assert w.texts["a.py"] == "agent\ntwo\n" and w.client.take()[-1][-1] == ["agent"]


def test_a_text_that_cannot_be_the_same_is_set_again_and_its_old_news_ignored(w):
    _lines(w, 0, 1, ["a", "b"], 9)
    assert w.client.take() == [("reset", "a.py", 1, ["one", "two"])]
    _lines(w, 0, 2, [], 1)
    assert w.texts["a.py"] == "one\ntwo\n"
    _lines(w, 0, 1, ["ok"], 2, generation=1)
    assert w.texts["a.py"] == "ok\ntwo\n"


def test_a_neovim_that_never_takes_an_edit_is_left(w):
    w.change("a.py", (0, 0), (0, 0), "x")
    for _ in range(20):
        w.session.told("settled", ["a.py", 0, False])
    assert "a.py" in w.why_lost


def test_keys_wait_for_a_call_sent_before_them_but_not_for_long(w):
    w.places["a.py"] = ((1, 1), (1, 1))
    w.session.caret_moved("a.py")
    w.session.key("text", "x")
    w.session.key("text", "<")
    assert [name for name, *_ in w.client.take()] == ["place"]
    _answer(w)
    assert w.client.take() == [("nvim_input", "x<lt>")]
    w.session.caret_moved("a.py")
    w.session.key("text", "y")
    w.client.take()
    _tell_mode(w, blocking=False)  # slow, not waiting for a key
    assert w.client.take() == []
    _tell_mode(w, blocking=True)
    assert w.client.take() == [("nvim_input", "y")]


def _tell_mode(w, blocking):
    """What Neovim is asked when it has answered nothing for a while."""
    w.calls.get(timeout=5)()
    assert w.client.take() == [("nvim_get_mode",)]
    w.client.waiting.pop().set_result({"mode": "n", "blocking": blocking})
    w.calls.get(timeout=5)()


def test_a_key_for_the_file_shown_next_never_goes_to_the_one_before(w):
    w.texts["b.py"], w.places["b.py"] = "bee\n", ((0, 0), (0, 0))
    w.session.show("b.py")
    w.session.key("text", "x")
    assert "nvim_input" not in [name for name, *_ in w.client.take()]
    _tell_mode(w, blocking=True)  # after `r`, in the file before: that is over
    assert w.client.take() == [("nvim_input", "<Esc>")]
    _answer(w)
    assert w.client.take() == [("nvim_input", "x")]


def test_a_key_typed_before_another_file_is_shown_goes_to_the_one_before(w):
    w.texts["b.py"], w.places["b.py"] = "bee\n", ((0, 0), (0, 0))
    w.session.caret_moved("a.py")
    w.session.key("text", "x")
    w.session.show("b.py")
    w.session.key("text", "y")
    assert [name for name, *_ in w.client.take()] == ["place"]
    _answer(w)
    sent = w.client.take()
    assert sent[0] == ("nvim_input", "x") and [name for name, *_ in sent[1:]] == ["open", "show", "place"]
    _answer(w)
    assert w.client.take() == [("nvim_input", "y")]


def test_keys_after_enter_wait_for_what_the_command_does(w):
    w.session.key("key", "Enter")
    w.session.key("text", "x")
    assert w.client.take() == [("nvim_input", "<CR>"), ("sync",)]
    _answer(w)
    assert w.client.take() == []
    w.session.told("synced", [])
    assert w.client.take() == [("nvim_input", "x")]


def test_a_caret_from_before_the_users_click_is_ignored(w):
    w.places["a.py"] = ((1, 1), (1, 1))
    w.session.caret_moved("a.py")
    w.session.told("state", [1, "a.py", "n", [0, 0], [0, 0], [], 0])
    assert w.places["a.py"] == ((1, 1), (1, 1))
    w.session.told("state", [2, "a.py", "n", [0, 2], [0, 2], [], 0])
    assert w.places["a.py"] == ((0, 2), (0, 2)) and w.client.take()[1:] == []


def test_a_prompt_to_press_enter_is_answered(w):
    w.session.told("redraw", [["msg_show", ["return_prompt", [[0, "Press ENTER", 0]], False]]])
    assert w.client.take() == [("nvim_input", "<CR>")] and "msg_show" in SCREEN_EVENTS


def test_news_of_a_closed_file_is_ignored(w):
    w.session.forget([])
    _lines(w, 0, 1, ["x"], 2)
    w.session.told("save", ["a.py", ""])
    w.session.told("close", ["a.py"])
    assert w.texts["a.py"] == "one\ntwo\n" and not w.saved and not w.closed
