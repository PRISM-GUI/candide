from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.panels import Panels
from candide.core.workspace import Workspace
from candide.plugins.lsp_language import LspLanguage, Spec


def _core(tmp_path):
    workspace = Workspace(tmp_path)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    return Core(
        workspace,
        documents,
        CodeModel(documents),
        Facts(None),
        Panels(),
        Commands(),
        languages,
    )


def test_formatting_without_a_session_answers_empty(tmp_path):
    core = _core(tmp_path)
    language = LspLanguage(core, Spec(language="python", server=["no-such-server"]))

    assert language.formatting_async("a.py", 4, True).result(5) == []
