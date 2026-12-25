import concurrent.futures

import pytest

from candide.core.code_model import (
    Call,
    CodeModel,
    Completion,
    HierarchyItem,
    Symbol,
    Unavailable,
)
from candide.core.documents import Documents
from candide.core.languages import Languages
from candide.core.location import Location, Position, Range
from candide.core.workspace import Workspace


class HierarchyProvider:
    ITEM = HierarchyItem(
        "x", "class", Location("a.py", Range(Position(0, 0), Position(0, 1)))
    )

    def subtypes_async(self, loc):
        return _answered([self.ITEM])

    def incoming_calls_async(self, loc):
        return _answered([Call(self.ITEM, ())])


class FakeProvider:
    def __init__(self, name: str = ""):
        self.name = name
        self.asked = []

    def definition(self, loc):
        self.asked.append(loc)
        return [Location("other.py", Range(Position(2, 0), Position(2, 3)))]

    def hover(self, loc):
        self.asked.append(loc)
        return "a hover"

    def completions(self, loc):
        self.asked.append(loc)
        return [Completion("sqrt", "sqrt()", "function")]

    def definition_async(self, loc):
        return _answered(self.definition(loc))

    def hover_async(self, loc):
        return _answered(self.hover(loc))

    def completions_async(self, loc):
        return _answered(self.completions(loc))

    def declaration_async(self, loc):
        return _answered(self.definition(loc))

    def references_async(self, loc):
        return _answered(self.definition(loc))

    def rename_async(self, loc, new_name):
        return _answered([])

    def document_symbols_async(self, path):
        return _answered(
            [
                Symbol(
                    f"{self.name}A",
                    "class",
                    Location("a.py", Range(Position(0, 0), Position(0, 1))),
                )
            ]
        )

    def workspace_symbols_async(self, query):
        return _answered(
            [
                Symbol(
                    f"{self.name}{query}",
                    "function",
                    Location("a.py", Range(Position(0, 0), Position(0, 1))),
                )
            ]
        )

    def formatting_async(self, path, tab_size, insert_spaces, lines=None):
        return _answered([])

    def code_actions_async(self, loc):
        return _answered([])

    def switch_source_header_async(self, path):
        return _answered("other.h")


class SlowWorkspaceProvider(FakeProvider):
    def __init__(self):
        super().__init__(name="slow")
        self.future: concurrent.futures.Future = concurrent.futures.Future()

    def workspace_symbols_async(self, query):
        return self.future


def _answered(value):
    future: concurrent.futures.Future = concurrent.futures.Future()
    future.set_result(value)
    return future


def _documents(tmp_path):
    source = tmp_path / "a.py"
    source.write_text("x = 1\n")
    documents = Documents(Languages.load_builtin(), workspace=Workspace(tmp_path))
    documents.open("a.py")
    return documents, Location("a.py", Range(Position(0, 0), Position(0, 1)))


def test_code_model_asks_the_provider_of_the_documents_language(tmp_path):
    documents, location = _documents(tmp_path)
    provider = FakeProvider()
    model = CodeModel(documents)
    model.add_provider("python", provider)

    assert model.definition(location)[0].path == "other.py"
    assert model.hover(location) == "a hover"
    assert model.completions(location) == [Completion("sqrt", "sqrt()", "function")]
    assert provider.asked == [location, location, location]


def test_no_provider_gives_empty_answers(tmp_path):
    documents, location = _documents(tmp_path)
    model = CodeModel(documents)

    assert model.definition(location) == []
    assert model.hover(location) is None
    assert model.completions(location) == []


def test_add_provider_refuses_to_replace_silently(tmp_path):
    documents, _ = _documents(tmp_path)
    model = CodeModel(documents)
    model.add_provider("python", FakeProvider())

    with pytest.raises(ValueError):
        model.add_provider("python", FakeProvider())


def test_code_model_offers_async_answers(tmp_path):
    documents, location = _documents(tmp_path)
    model = CodeModel(documents)
    model.add_provider("python", FakeProvider())

    definition = model.definition_async(location)
    hover = model.hover_async(location)
    completions = model.completions_async(location)

    assert definition.result(5)[0].path == "other.py"
    assert hover.result(5) == "a hover"
    assert completions.result(5) == [Completion("sqrt", "sqrt()", "function")]


def test_no_provider_gives_empty_async_answers(tmp_path):
    documents, location = _documents(tmp_path)
    model = CodeModel(documents)

    assert model.declaration_async(location).result(5) == []
    assert model.references_async(location).result(5) == []
    assert model.switch_source_header_async("a.py").result(5) is None


def test_code_model_offers_the_new_async_answers(tmp_path):
    documents, location = _documents(tmp_path)
    model = CodeModel(documents)
    model.add_provider("python", FakeProvider())

    declaration = model.declaration_async(location)
    references = model.references_async(location)
    switch = model.switch_source_header_async("a.py")

    assert declaration.result(5)[0].path == "other.py"
    assert references.result(5)[0].path == "other.py"
    assert switch.result(5) == "other.h"


def test_no_provider_gives_empty_symbol_answers(tmp_path):
    documents, _ = _documents(tmp_path)
    model = CodeModel(documents)

    assert model.document_symbols_async("a.py").result(5) == []
    assert model.workspace_symbols_async("q").result(5) == []


def test_no_provider_gives_an_empty_rename(tmp_path):
    documents, location = _documents(tmp_path)
    model = CodeModel(documents)

    assert model.rename_async(location, "b").result(5) == []


def test_no_provider_gives_an_empty_formatting(tmp_path):
    documents, _ = _documents(tmp_path)
    model = CodeModel(documents)
    model.add_provider("c", FakeProvider())

    assert model.formatting_async("a.py", 4, True).result(5) == []


def test_no_provider_gives_empty_code_actions(tmp_path):
    documents, location = _documents(tmp_path)
    model = CodeModel(documents)
    model.add_provider("c", FakeProvider())

    assert model.code_actions_async(location).result(5) == []


def test_document_symbols_ask_the_provider_of_the_documents_language(tmp_path):
    documents, _ = _documents(tmp_path)
    model = CodeModel(documents)
    model.add_provider("python", FakeProvider("p"))

    assert model.document_symbols_async("a.py").result(5) == [
        Symbol("pA", "class", Location("a.py", Range(Position(0, 0), Position(0, 1))))
    ]


def test_workspace_symbols_come_back_from_every_provider_in_order(tmp_path):
    documents, _ = _documents(tmp_path)
    model = CodeModel(documents)
    model.add_provider("python", FakeProvider("py"))
    model.add_provider("c", FakeProvider("c"))

    assert model.workspace_symbols_async("q").result(5) == [
        Symbol(
            "pyq", "function", Location("a.py", Range(Position(0, 0), Position(0, 1)))
        ),
        Symbol(
            "cq", "function", Location("a.py", Range(Position(0, 0), Position(0, 1)))
        ),
    ]


def test_a_slow_provider_delays_the_workspace_answer(tmp_path):
    documents, _ = _documents(tmp_path)
    model = CodeModel(documents)
    model.add_provider("python", FakeProvider("py"))
    slow = SlowWorkspaceProvider()
    model.add_provider("c", slow)

    combined = model.workspace_symbols_async("q")
    assert not combined.done()

    slow.future.set_result(
        [
            Symbol(
                "sq",
                "function",
                Location("a.py", Range(Position(0, 0), Position(0, 1))),
            )
        ]
    )

    assert combined.result(5) == [
        Symbol(
            "pyq", "function", Location("a.py", Range(Position(0, 0), Position(0, 1)))
        ),
        Symbol(
            "sq", "function", Location("a.py", Range(Position(0, 0), Position(0, 1)))
        ),
    ]


@pytest.mark.parametrize(
    "ask",
    [
        "incoming_calls_async",
        "outgoing_calls_async",
        "supertypes_async",
        "subtypes_async",
    ],
)
def test_hierarchy_without_a_provider_is_unavailable(tmp_path, ask):
    documents, location = _documents(tmp_path)
    model = CodeModel(documents)
    with pytest.raises(Unavailable, match="no language server"):
        getattr(model, ask)(location).result(1)


def test_hierarchy_goes_to_the_provider_of_the_language(tmp_path):
    documents, at = _documents(tmp_path)
    model = CodeModel(documents)
    model.add_provider("python", HierarchyProvider())

    assert model.subtypes_async(at).result(1) == [HierarchyProvider.ITEM]
    assert model.incoming_calls_async(at).result(1) == [
        Call(HierarchyProvider.ITEM, ())
    ]
