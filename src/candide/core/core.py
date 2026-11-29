from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.panels import Panels
from candide.core.workspace import Workspace


class Core:
    def __init__(
        self,
        workspace: Workspace,
        documents: Documents,
        code_model: CodeModel,
        facts: Facts,
        panels: Panels,
        commands: Commands,
        languages: Languages,
    ):
        self.workspace = workspace
        self.documents = documents
        self.code_model = code_model
        self.facts = facts
        self.panels = panels
        self.commands = commands
        self.languages = languages
        commands.command("facts.query")(self._facts_query)

    def _facts_query(self, sql: str) -> list[dict]:
        """Query the facts with read-only SQL."""
        return self.facts.query(sql)
