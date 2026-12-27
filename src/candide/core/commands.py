import contextvars
import inspect
from dataclasses import dataclass
from typing import Any, Callable

import pydantic


# The agent session that runs a command, for the few whose answer depends on it; None for the user.
CALLER: contextvars.ContextVar[int | None] = contextvars.ContextVar("caller", default=None)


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
    def __init__(self) -> None:
        self._commands: dict[str, _Command] = {}

    def command(
        self, name: str, *, mutating: bool = False,
        asks: Callable[[dict], bool] | None = None, always_asks: bool | Callable[[dict], bool] = False,
        shows: Callable[[dict], dict] | None = None,
    ) -> Callable:
        def register(function: Callable) -> Callable:
            if name in self._commands:
                raise ValueError(f"command {name!r} is already registered")
            model = _arguments_model(name, function)
            self._commands[name] = _Command(
                function,
                model,
                CommandInfo(
                    name, function.__doc__ or "", mutating or always_asks is True, model.model_json_schema(), asks, always_asks, shows
                ),
            )
            return function

        return register

    def run(self, name: str, /, **args) -> Any:  # "/": a command may take a `name` too
        command = self._commands[name]
        validated = command.model(**args)
        return command.function(
            **{field: getattr(validated, field) for field in command.model.model_fields}
        )

    def list(self) -> list[CommandInfo]:
        return [command.info for command in self._commands.values()]
