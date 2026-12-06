import json

from candide.core.exception_filters import ExceptionFilter, ExceptionFilters, read_saved, write_saved

RAISED = ExceptionFilter("raised", "Raised Exceptions", False)
UNCAUGHT = ExceptionFilter("uncaught", "Uncaught Exceptions", True)


def test_a_filter_is_on_by_its_default_until_the_user_chooses():
    filters = ExceptionFilters()
    filters.offer([RAISED, UNCAUGHT])

    assert filters.enabled() == ["uncaught"]
    assert filters.toggle("raised") is True
    assert filters.toggle("uncaught") is False
    assert filters.enabled() == ["raised"]


def test_toggling_a_filter_the_adapter_did_not_offer_does_nothing():
    filters = ExceptionFilters()
    filters.offer([RAISED])

    assert filters.toggle("nonsense") is None
    assert filters.to_data() == {}


def test_observers_hear_an_offer_and_a_toggle():
    filters = ExceptionFilters()
    heard = []
    filters.observe(lambda: heard.append(filters.enabled()))

    filters.offer([RAISED, UNCAUGHT])
    filters.toggle("raised")

    assert heard == [["uncaught"], ["raised", "uncaught"]]


def test_the_choices_survive_a_save_and_a_load_and_unknown_ids_are_ignored(tmp_path):
    file = tmp_path / "exception_filters.json"
    first = ExceptionFilters()
    first.offer([RAISED, UNCAUGHT])
    first.toggle("raised")
    first.toggle("uncaught")
    write_saved(file, first.to_data())

    second = ExceptionFilters()
    second.restore({**read_saved(file), "gone": True})
    second.offer([RAISED, UNCAUGHT])

    assert second.enabled() == ["raised"]


def test_a_file_that_is_missing_broken_huge_or_of_the_wrong_shape_loads_nothing(tmp_path):
    assert read_saved(tmp_path / "none.json") == {}
    for name, text in {
        "broken": "{not json",
        "list": "[1, 2]",
        "huge": json.dumps({"x": True, "pad": "y" * 200_000}),
    }.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
        assert read_saved(tmp_path / name) == {}, name


def test_only_boolean_choices_with_short_text_ids_are_loaded(tmp_path):
    file = tmp_path / "f.json"
    file.write_text(
        json.dumps({"raised": True, "uncaught": "yes", "n": 1, "x" * 500: True, "ok": False}), encoding="utf-8"
    )

    assert read_saved(file) == {"raised": True, "ok": False}


def test_a_flood_of_ids_is_cut_to_the_first_hundred(tmp_path):
    file = tmp_path / "f.json"
    file.write_text(json.dumps({f"id{n}": True for n in range(5000)}), encoding="utf-8")

    assert len(read_saved(file)) == 100


def test_a_symlinked_file_is_not_read_or_written_through(tmp_path):
    target = tmp_path / "target.json"
    target.write_text(json.dumps({"raised": True}), encoding="utf-8")
    link = tmp_path / "link.json"
    link.symlink_to(target)

    assert read_saved(link) == {}
    try:
        write_saved(link, {"raised": False})
    except OSError:
        pass
    assert json.loads(target.read_text(encoding="utf-8")) == {"raised": True}


def test_a_toggle_is_saved_in_the_project_and_loaded_when_it_is_opened_again(tmp_path):
    from candide.core.core import open_workspace

    first = open_workspace(tmp_path)
    try:
        first.exception_filters.offer([RAISED, UNCAUGHT])
        first.exception_filters.toggle("raised")
        saved = json.loads((tmp_path / ".candide" / "exception_filters.json").read_text(encoding="utf-8"))
        assert saved == {"raised": True}
    finally:
        first.close()

    second = open_workspace(tmp_path)
    try:
        second.exception_filters.offer([RAISED, UNCAUGHT])
        assert second.exception_filters.enabled() == ["raised", "uncaught"]
    finally:
        second.close()
