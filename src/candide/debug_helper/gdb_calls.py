"""Run by gdb as it starts. An expression may call a function of the program (`v.size()`), and gdb's own server of the Debug Adapter Protocol
(seen in 18.1) then tells that the program went on and stopped again, and forgets the frames and values it named: a watch would be asked again at
each such stop, for ever. After `f("text")`, which calls another function first to have room for the text, it even takes the program for one that
runs, and refuses all that follows. Here the server does not hear of what runs for an expression only."""

import contextlib

import gdb

# What Candide sends of a text the user typed that may be an expression, and to ask our own functions.
FOR_AN_ANSWER = ("print -- ", "python candide_")


@contextlib.contextmanager
def _unheard(listeners, forget=()):
    """A real stop in what was called, at a breakpoint, is heard: then it must `forget` the frames it knew."""
    stops, connected = [], []
    heard = stops.append
    gdb.events.stop.connect(heard)
    for registry, listener in listeners:
        with contextlib.suppress(ValueError):  # it does not listen
            registry.disconnect(listener)
            connected.append((registry, listener))
    try:
        yield
    finally:
        for registry, listener in connected:
            registry.connect(listener)
        gdb.events.stop.disconnect(heard)
        for each in forget if stops else ():
            each(stops[0])


def _keep_quiet():
    from gdb.dap import evaluate, events, frames, globalvars, scopes, varref

    forget = [frames._clear_frame_ids, varref.clear_vars, scopes.clear_scopes, globalvars.clear]
    listeners = [(gdb.events.cont, each) for each in (events._cont, *forget)] + [(gdb.events.inferior_call, events._on_inferior_call)]
    value_of, run = evaluate._evaluate, evaluate._repl

    def value(*given, **named):
        with _unheard(listeners, forget):
            return value_of(*given, **named)

    def command(text, *given, **named):
        with _unheard(listeners, forget) if text.startswith(FOR_AN_ANSWER) else contextlib.nullcontext():
            return run(text, *given, **named)

    evaluate._evaluate, evaluate._repl = value, command


try:
    _keep_quiet()
except (ImportError, AttributeError):
    pass  # another version of gdb, made otherwise: it does as it does
