from candide.core.code_model import Completion
from candide.core.snippets import Snippet, completions, for_language, from_code, is_name, kept_snippets, key_of, shown

KEPT = {
    ":today": Snippet("2026"),
    "python:main": Snippet('if __name__ == "__main__":\n\t$0', "python"),
    "cpp:main": Snippet("int main() {\n\t$0\n\\}", "cpp"),
}


def test_a_name_is_kept_once_for_each_language_and_another_candide_loses_nothing(tmp_path):
    here, there = kept_snippets(tmp_path / "a" / "snippets.json"), kept_snippets(tmp_path / "a" / "snippets.json")
    for name in ("python:main", "cpp:main"):
        here.keep(name, KEPT[name])
    there.keep(key_of("today", ""), KEPT[":today"])
    here.keep(key_of("start", "cpp"), KEPT["cpp:main"], instead_of="cpp:main")
    assert list(here.all()) == ["python:main", "cpp:start", ":today"]
    there.reload()
    assert there.all() == here.all()


def test_those_of_the_language_come_first_and_those_whose_name_is_being_typed_only():
    assert list(for_language(KEPT, "python")) == ["python:main", ":today"]
    assert list(for_language(KEPT, None)) == [":today"]
    main = Completion("main", KEPT["cpp:main"].text, "your snippet", True)
    assert completions(KEPT, "cpp", "  ma") == [main]
    assert completions(KEPT, "cpp", "x.") == [main, Completion("today", "2026", "your snippet", True)]
    assert completions(KEPT, "cpp", "remain") == []


def test_code_becomes_a_snippet_without_its_margin_and_with_nothing_to_fill_in():
    code = '    def f(x):\n        return {"a": "$x\\n"}\n\n    # end\n'
    assert from_code(code, 4) == 'def f(x):\n\treturn {"a": "\\$x\\\\n"\\}\n\n# end'
    assert from_code("  a\n     b", 4) == "a\n   b"


def test_its_name_is_a_word_and_a_row_shows_its_first_line():
    assert is_name("for-each") and not is_name("for each") and not is_name("")
    assert shown("\n  a\n b") == "a \u2026" and shown("a") == "a" and shown("") == ""
