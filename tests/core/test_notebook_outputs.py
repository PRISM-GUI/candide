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
    assert kept[0]["text"] == ["100 %\n", "end\r\n"]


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
