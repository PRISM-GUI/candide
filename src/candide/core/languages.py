import fnmatch
import pathlib
import tomllib
from dataclasses import dataclass, field

_BUNDLED = pathlib.Path(__file__).parent.parent / "languages"


@dataclass(frozen=True)
class Server:
    name: str
    command: list[str]
    settings: dict = field(default_factory=dict)
    install: str | None = None  # a bare pip project name that installs the server's program


@dataclass(frozen=True)
class Language:
    name: str
    patterns: list[str]
    highlight: str
    display: str = ""
    servers: list[Server] = field(default_factory=list)  # the first one is the default
    # The command that runs a file, "{python}" and "{path}" filled in; empty: none to run.
    run: list[str] = field(default_factory=list)

    @property
    def display_name(self) -> str:
        return self.display or self.name.capitalize()


def _load(path: pathlib.Path) -> Language:
    data = tomllib.loads(path.read_text())
    servers = [Server(**entry) for entry in data.pop("servers", [])]
    return Language(**data, servers=servers)


class Languages:
    def __init__(self, languages: list[Language]):
        self._languages = languages

    @classmethod
    def load_builtin(cls) -> "Languages":
        return cls([_load(path) for path in sorted(_BUNDLED.glob("*.toml"))])

    def for_path(self, path: str) -> Language | None:
        name = pathlib.Path(path).name
        return next(
            (
                language
                for language in self._languages
                if any(fnmatch.fnmatch(name, pattern) for pattern in language.patterns)
            ),
            None,
        )

    def all(self) -> list[Language]:
        return list(self._languages)

    def get(self, name: str) -> Language | None:
        return next(
            (language for language in self._languages if language.name == name), None
        )
