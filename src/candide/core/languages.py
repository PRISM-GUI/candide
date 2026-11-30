import fnmatch
import pathlib
import tomllib
from dataclasses import dataclass, field

_BUNDLED = pathlib.Path(__file__).parent.parent / "languages"


@dataclass(frozen=True)
class Language:
    name: str
    patterns: list[str]
    highlight: str
    server: list[str] | None = None
    server_settings: dict = field(default_factory=dict)


def _load(path: pathlib.Path) -> Language:
    return Language(**tomllib.loads(path.read_text()))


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

    def get(self, name: str) -> Language | None:
        return next(
            (language for language in self._languages if language.name == name), None
        )
