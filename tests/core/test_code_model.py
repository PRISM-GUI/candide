import concurrent.futures

import pytest

from candide.core.code_model import CodeModel, Completion
from candide.core.documents import Documents
from candide.core.languages import Languages
from candide.core.location import Location, Position, Range
from candide.core.workspace import Workspace


class FakeProvider:
    def __init__(self):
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

    def switch_source_header_async(self, path):
        return _answered("other.h")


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
