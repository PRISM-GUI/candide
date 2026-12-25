import candide.core.notebook_outputs as outputs_module
from candide.core.notebook_outputs import Results


def _stream(text, name="stdout"):
    return {"output_type": "stream", "name": name, "text": text}


def _given(*outputs):
    results = Results()
    for output in outputs:
        results.add(output)
    return results.outputs


def test_what_is_printed_in_pieces_is_one_output_of_whole_lines():
    kept = _given(_stream("a"), _stream("b\nc\n"), _stream("d"), _stream("oh", "stderr"), _stream("e"))
    assert [(each["name"], each["text"]) for each in kept] == [("stdout", ["ab\n", "c\n", "d"]), ("stderr", ["oh"]), ("stdout", ["e"])]


def test_a_progress_bar_leaves_its_last_state():
    kept = _given(*[_stream(f"\r{n} %") for n in range(101)], _stream("\nend\r\n"))
    assert kept[0]["text"] == ["100 %\n", "end\n"]


def _bar(position, percent):
    """What tqdm writes for one of several bars."""
    return "\n" * position + f"\r{percent:3}%|{'#' * (percent // 10):10}| {percent}/100" + "\x1b[A" * position


def test_several_progress_bars_each_keep_their_line():
    pieces = [_stream(_bar(position, percent), "stderr") for percent in (0, 50, 100) for position in (0, 1)]
    (kept,) = _given(*pieces, _stream("\n\n", "stderr"), _stream("done", "stderr"))
    assert kept["text"] == ["100%|##########| 100/100\n", "100%|##########| 100/100\n", "done"]


def test_what_is_written_over_a_line_leaves_the_rest_of_it():
    assert _given(_stream("abcdef\rxy"))[0]["text"] == ["xycdef"]
    assert _given(_stream("abcdef\r\x1b[Kxy"))[0]["text"] == ["xy"]
    assert _given(_stream("ab\x08c"))[0]["text"] == ["ac"]
    assert _given(_stream("one\ntwo\nthree\x1b[2A\r\x1b[Jnew"))[0]["text"] == ["new"]


def test_colours_are_kept_where_they_were_drawn_over():
    kept = _given(*[_stream(f"\r\x1b[32m{'#' * n}\x1b[0m {n}") for n in (1, 2, 3)])
    assert kept[0]["text"] == ["\x1b[32m###\x1b[0m 3"]


def test_a_bar_drawn_for_hours_is_not_too_much(monkeypatch):
    monkeypatch.setattr(outputs_module, "MOST_TEXT", 1000)
    (kept,) = _given(*[_stream(f"\r{n:3} %") for n in range(1000)], _stream("\nend"))
    assert kept["text"] == ["999 %\n", "end"]


def test_an_output_is_drawn_again_in_its_place():
    results = Results()
    old = results.add({"output_type": "execute_result", "data": {"text/plain": "0 %"}, "metadata": {}, "execution_count": 2})
    results.add(_stream("after"))
    new = results.draw_again(old, {"data": {"text/plain": "9 %"}, "metadata": {}})
    assert results.outputs[0] is new and new["data"] == {"text/plain": ["9 %"]} and new["execution_count"] == 2
    assert results.draw_again(old, {"data": {}}) is None


def test_an_output_drawn_again_as_something_too_large_stays(monkeypatch):
    monkeypatch.setattr(outputs_module, "MOST_DATA", 1000)
    results = Results()
    old = results.add({"output_type": "display_data", "data": {"text/plain": "x"}, "metadata": {}})
    assert results.draw_again(old, {"data": {"text/plain": "x" * 2000}}) is None and results.outputs == [old]
    for _ in range(100):
        old = results.draw_again(old, {"data": {"text/plain": "x" * 500}})
    assert old["data"]["text/plain"] == ["x" * 500]


def test_a_result_is_kept_in_jupyters_form():
    data = {"text/plain": "a\nb", "image/png": "QUJD\n", "application/json": {"b": 1, "a": 2}}
    (kept,) = _given({"output_type": "execute_result", "data": data, "metadata": None, "execution_count": 3, "more": 1})
    assert list(kept) == ["data", "execution_count", "metadata", "output_type"]
    assert kept["data"] == {"application/json": {"a": 2, "b": 1}, "image/png": "QUJD\n", "text/plain": ["a\n", "b"]}


def test_what_is_no_output_is_left_out():
    assert _given({"output_type": "script"}, {}) == []
    (kept,) = _given({"output_type": "error", "ename": 3, "evalue": None, "traceback": "x"})
    assert kept == {"ename": "", "evalue": "", "output_type": "error", "traceback": []}


def test_a_cell_that_gives_too_much_is_cut_and_says_so_once(monkeypatch):
    monkeypatch.setattr(outputs_module, "MOST_TEXT", 1000)
    kept = _given(*[_stream("x" * 99 + "\n")] * 50, {"output_type": "error", "ename": "E", "evalue": "", "traceback": []})
    assert len(kept) == 3 and len(kept[0]["text"]) == 10 and "too much" in kept[1]["text"][0] and kept[2]["ename"] == "E"


def test_clear_waits_for_the_next_output_when_asked():
    results = Results()
    results.add(_stream("one\n"))
    results.clear(wait=True)
    assert results.outputs
    results.add(_stream("two\n"))
    assert results.outputs[0]["text"] == ["two\n"]
    results.clear()
    assert results.outputs == []
