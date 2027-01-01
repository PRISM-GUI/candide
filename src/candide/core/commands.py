import contextlib
import contextvars
import inspect
import logging
import threading
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from typing import Any, Callable

import pydantic


_LOGGER = logging.getLogger(__name__)
# The agent session that runs a command, for the few whose answer depends on it; None for the user.
CALLER: contextvars.ContextVar[int | None] = contextvars.ContextVar("caller", default=None)


# The names registered meanwhile by this thread, for who takes them away together.
_GATHERED: contextvars.ContextVar[list[str] | None] = contextvars.ContextVar("gathered", default=None)


@dataclass(frozen=True)
class CommandInfo:
    name: str
    doc: str
    mutating: bool
    schema: dict
    asks: Callable[[dict], bool] | None = None  # whether these arguments need the user's approval
    # Whether they need it also of an agent whose requests are approved by themselves: it reaches beyond this computer
    always_asks: bool | Callable[[dict], bool] = False
    # What the user who is asked reads: the arguments alone may not tell what is done
    shows: Callable[[dict], dict] | None = None

    def shown(self, arguments: dict) -> dict:
        return arguments if self.shows is None else self.shows(arguments)

    def needs_approval(self, arguments: dict) -> bool:
        return self.mutating or (self.asks is not None and self.asks(arguments)) or self.insists(arguments)

    def insists(self, arguments: dict) -> bool:
        return self.always_asks(arguments) if callable(self.always_asks) else self.always_asks


@dataclass(frozen=True)
class _Command:
    function: Callable
    model: type[pydantic.BaseModel]
    info: CommandInfo


def _arguments_model(name: str, function: Callable) -> type[pydantic.BaseModel]:
    fields = {}
    for parameter in inspect.signature(function, eval_str=True).parameters.values():
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
            raise TypeError(f"{name}: *args and **kwargs are not supported")
        annotation = (
            Any
            if parameter.annotation is inspect.Parameter.empty
            else parameter.annotation
        )
        default = (
            ... if parameter.default is inspect.Parameter.empty else parameter.default
        )
        fields[parameter.name] = (annotation, default)
    return pydantic.create_model(
        f"{name}_arguments",
        __config__=pydantic.ConfigDict(extra="forbid"),
        **fields,
    )


class Commands:
    """Any thread: a plugin comes or goes on a worker while others run and list them, so each change makes another dict."""

    def __init__(self) -> None:
        self._commands: dict[str, _Command] = {}
        self._changing = threading.Lock()
        self._observers: list[Callable[[], None]] = []

    def observe(self, changed: Callable[[], None]) -> Callable[[], None]:
        """`changed` is called on the thread that adds or removes some."""
        self._observers.append(changed)
        return lambda: self._observers.remove(changed) if changed in self._observers else None

    @contextlib.contextmanager
    def gathered(self) -> Iterator[list[str]]:
        """The names of those this thread registers meanwhile, for `remove`."""
        names: list[str] = []
        token = _GATHERED.set(names)
        try:
            yield names
        finally:
            _GATHERED.reset(token)

    def remove(self, names: Collection[str]) -> None:
        with self._changing:
            self._commands = {name: command for name, command in self._commands.items() if name not in names}
        self._tell()

    def _tell(self) -> None:
        for changed in list(self._observers):
            try:
                changed()
            except Exception:
                _LOGGER.exception("an observer of the commands failed")

    def command(
        self, name: str, *, mutating: bool = False,
        asks: Callable[[dict], bool] | None = None, always_asks: bool | Callable[[dict], bool] = False,
        shows: Callable[[dict], dict] | None = None,
    ) -> Callable:
        def register(function: Callable) -> Callable:
            model = _arguments_model(name, function)
            info = CommandInfo(
                name, function.__doc__ or "", mutating or always_asks is True, model.model_json_schema(), asks, always_asks, shows
            )
            self._add(name, _Command(function, model, info))
            return function

        return register

    def _add(self, name: str, command: _Command) -> None:
        with self._changing:
            if name in self._commands:
                raise ValueError(f"command {name!r} is already registered")
            self._commands = {**self._commands, name: command}
        if (gathered := _GATHERED.get()) is not None:
            gathered.append(name)
        self._tell()

    def run(self, name: str, /, **args) -> Any:  # "/": a command may take a `name` too
        command = self._commands[name]
        validated = command.model(**args)
        return command.function(
            **{field: getattr(validated, field) for field in command.model.model_fields}
        )

    def __contains__(self, name: str) -> bool:
        return name in self._commands

    def list(self) -> list[CommandInfo]:
        return [command.info for command in self._commands.values()]
