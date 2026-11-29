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
