from __future__ import annotations

from candide.core.core import Core
from candide.core.languages import Languages
from candide.core.workspace import BuildFolder
from candide.plugins.lsp_language import LspLanguage, Spec, language_server

LANGUAGE = "python"
SERVER = ["basedpyright-langserver", "--stdio"]
# the text comes in on stdin; --stdin-filename tells ruff which file it is, so the
# project's ruff configuration applies
FORMATTER = ("ruff", "format", "--stdin-filename", "{path}", "-")


def _language_server(languages: Languages, name: str) -> list[str]:
    return language_server(languages, name, SERVER)


def _settings(core: Core, folder: BuildFolder | None) -> dict:
    paths = [str(path) for path in folder.python_paths] if folder is not None else []
    bundle = core.languages.get(LANGUAGE)
    settings = dict(bundle.server_settings) if bundle is not None else {}
    for section in ("basedpyright", "python"):
        analysis = settings.setdefault(section, {}).setdefault("analysis", {})
        analysis["extraPaths"] = paths
    return settings


def _diagnostics_list(core: Core):
    def diagnostics_list(path: str | None = None) -> list[dict]:
        """List the diagnostics, optionally for one path."""
        rows = core.facts.query(
            "select path, start_line, start_char, end_line, end_char, version, message, "
            "json_extract_string(data, '$.severity') as severity "
            "from facts where kind = 'diagnostic' order by path, start_line, start_char"
        )
        if path is None:
            return rows
        return [row for row in rows if row["path"] == path]

    return diagnostics_list


def activate(core: Core):
    plugin = LspLanguage(
        core, Spec(LANGUAGE, SERVER, settings=_settings, formatter=FORMATTER)
    )
    # simplify: the Python plugin owns the language-neutral diagnostics.list; move it to the
    # core when a build has no Python plugin.
    core.commands.command("diagnostics.list")(_diagnostics_list(core))
    return plugin.stop
