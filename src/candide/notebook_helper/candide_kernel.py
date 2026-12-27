"""Runs in the project's own Python (`python -I candide_kernel.py`): starts that Python's Jupyter kernel in the current
folder, or the kernel its argument describes (a kernelspec's JSON, for R or Julia), and speaks for it, one JSON object
a line. Only the standard library and what ipykernel brings.

In:  {"do": "run", "code": "..."}, one at a time, with "profile": a file that tells afterwards where its time went, "file": the script the code is of, its lines
     where they are in it, "debug": the port on this machine where a debugger waits for the kernel; {"do": "interrupt"}; {"do": "answer", "text": "..."} to what the cell
     asks; {"do": "ask", "number": n, "code": an expression}, between two cells: nothing of it shows;
     {"do": "complete", "number": n, "code": "...", "at": the caret's character}, between two cells too. The end of the input ends the kernel.
Out: {"say": ...}: undebugged (why: the code did not run), ready, missing (package), failed (why), count (count), output (output, and its display when it has a
     name), late (output, and run: the number of the run that has ended, from 1, whose threads give it), update (display, output), ask (prompt, password), clear (wait), done, told (number, text: the string the expression gave, or why: it gave none; for "complete", JSON:
     "names", "types" beside them, "start" and "end" of what they replace), died.
"""

import ast
import collections
import json
import os
import queue
import shutil
import sys
import tempfile
import threading

_READY_SECONDS = 60
_LONGEST_FOLDER = 90  # the name of a socket has at most 103 bytes on macOS, 107 on Linux
_TURN_SECONDS = 0.2
_IDLE_SECONDS = 0.5  # between two looks at what an ended cell's threads say
_MOST_NAMES = 2000  # that could go at the caret
_MOST_RUNS = 1000  # whose threads are still heard
_LATE = ("stream", "display_data")
_MOST_OF_A_MESSAGE = 24_000_000  # characters; Candide reads no longer line
_SAMPLER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sampler.py")
_NOTE = """\
exec(compile(open(%(path)r, encoding="utf-8").read(), %(path)r, "exec"), __import__("sys").modules.setdefault(
    "candide_sampler", __import__("types").ModuleType("candide_sampler")).__dict__)
__import__("sys").modules["candide_sampler"].start_here(%(out)r)
"""  # it leaves no name in the notebook
# What Python says of the code names the script, and a breakpoint there is met. A debugger takes "<frozen" for what is not the user's: it never
# pauses in the lines below, else it would do so at once where an interrupt has just ended a pause.
_OURS = "# Candide's\n"
_IN_FILE = "get_ipython().compile.cache = lambda code, *_, **__: '<frozen candide>' if code.startswith(%r) else %r\n"
_IN_NO_FILE = "get_ipython().compile.__dict__.pop('cache', None)\n"
_DEBUGGED = _OURS + '__import__("debugpy").connect(("127.0.0.1", %d))'  # returns once the debugger has the breakpoints
# Else a second debugger never connects, takes the thread for one that is still paused, and a cell that runs again, whose code is equal to
# the last one's, for one it watches already. It leaves no name in the notebook.
_LEFT = _OURS + """\
__import__("debugpy.server.api", fromlist=["pydevd"]).pydevd.stoptrace()
(lambda info: info and (setattr(info, "pydev_state", 1), setattr(info, "pydev_step_cmd", -1)))(
    getattr(__import__("threading").current_thread(), "additional_info", None)
)
[vars(each).get("_code_to_func_code_info_cache", {}).clear() for name, each in [*__import__("sys").modules.items()] if "_pydevd_sys_mon" in name]
"""
_BUILT = os.environ.get("CANDIDE_BUILT", "")
_IMPORTS_BUILT = _OURS + "(lambda path, built: path.__setitem__(slice(None), [*built, *(each for each in path if each not in built)]))(__import__('sys').path, %r)"
# Qt's pictures show as such, not as <PySide6.QtGui.QPixmap object at 0x...>. Told by name: nothing of Qt is imported.
_QT_PICTURES = _OURS + """\
def _candide(formatter):
    def draw(picture):
        core = __import__(type(picture).__module__.rsplit(".", 1)[0] + ".QtCore", fromlist=["QBuffer"])
        data = core.QByteArray()
        buffer = core.QBuffer(data)
        buffer.open(getattr(core.QIODevice, "OpenModeFlag", core.QIODevice).WriteOnly)
        return data.data() if picture.save(buffer, "PNG") else None
    for binding in ("PySide6", "PyQt6", "PySide2", "PyQt5"):
        for name in ("QImage", "QPixmap"):
            formatter.for_type_by_name(binding + ".QtGui", name, draw)
_candide(get_ipython().display_formatter.formatters["image/png"])
del _candide
"""
_NOTED = '__import__("sys").modules["candide_sampler"].end_here()'
_OUTPUTS = {
    "stream": ("name", "text"),
    "display_data": ("data", "metadata"),
    "execute_result": ("data", "execution_count", "metadata"),
    "error": ("ename", "evalue", "traceback"),
}


def main():
    say = _speaker()
    told = json.loads(sys.argv[1]) if len(sys.argv) > 1 else None
    try:
        if told is None:
            import ipykernel  # noqa: F401
        from jupyter_client.kernelspec import KernelSpec, KernelSpecManager
        from jupyter_client.manager import KernelManager
    except ImportError as error:
        return say("missing", package=error.name or "ipykernel", why=str(error))

    class Told(KernelSpecManager):
        """Knows the kernel Candide read and the user agreed to, whatever the files say now."""

        def get_kernel_spec(self, kernel_name):
            return KernelSpec(**told)

    # Without folders to look in, python3 is this Python's own kernel: a kernelspec file could name any program.
    specs = KernelSpecManager(kernel_dirs=[]) if told is None else Told(kernel_dirs=[])
    folder = _private_folder() if told is None else None  # not every other kernel can
    private = {"transport": "ipc", "connection_file": os.path.join(folder, "k.json")} if folder else {}
    manager = KernelManager(kernel_name="python3" if told is None else "told", kernel_spec_manager=specs, **private)
    try:
        manager.start_kernel(cwd=os.getcwd())
        client = manager.client()
        client.start_channels()
        client.wait_for_ready(timeout=_READY_SECONDS)
        say("ready")
        _Conversation(manager, client, _asked(), say, can_note=told is None).go_on()
    except Exception as error:
        say("failed", why="%s: %s" % (type(error).__name__, error))
    finally:
        if manager.has_kernel:
            manager.shutdown_kernel(now=True)
        if folder:
            shutil.rmtree(folder, ignore_errors=True)


def _private_folder():
    """For the sockets the kernel speaks through: the computer's other users can read what goes through a port of it. None where there are no such
    sockets, or their names would be too long."""
    if os.name != "posix":
        return None
    folder = tempfile.mkdtemp(prefix="candide-")
    if len(os.fsencode(folder)) <= _LONGEST_FOLDER:
        return folder
    os.rmdir(folder)
    return None


def _speaker():
    """Writes to what was the output: from here on, what anything prints goes to the error output."""
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    os.dup2(2, 1)

    def say(what, **more):
        line = json.dumps(dict(more, say=what), default=str)
        if len(line) > _MOST_OF_A_MESSAGE:
            line = json.dumps({"say": "output", "output": _too_large(len(line))})
        out.write(line + "\n")
        out.flush()

    return say


def _too_large(size):
    return {"output_type": "stream", "name": "stderr", "text": "[a result of %d MB is not shown]\n" % (size // 1_000_000)}


def _asked():
    """What Candide asks, as it comes; None at the end of the input."""
    asked = queue.Queue()

    def read():
        for line in sys.stdin.buffer:
            asked.put(json.loads(line))
        asked.put(None)

    threading.Thread(target=read, daemon=True).start()
    return asked


class _Ended(Exception):
    """Candide closed the input."""


class _Conversation:
    def __init__(self, manager, client, asked, say, can_note=False):
        self._can_note = can_note  # the kernel is a Python
        self._manager, self._client, self._asked, self._say = manager, client, asked, say
        self._waits_for_answer = False
        self._file = ""
        self._runs = {}  # the message that asked for each -> its number
        self._ran = 0
        self._held = collections.deque()  # asked while the kernel answered another question

    def go_on(self):
        try:
            if self._can_note:
                self._aside(_QT_PICTURES)
            if _BUILT and self._can_note:
                self._aside(_IMPORTS_BUILT % [folder for folder in _BUILT.split(os.pathsep) if folder])
            while self._manager.is_alive():
                self._hear_late()
                wanted = self._held.popleft() if self._held else self._next(_IDLE_SECONDS)
                if wanted is not None and wanted["do"] == "ask":
                    self._tell(wanted["number"], wanted["code"])
                if wanted is not None and wanted["do"] == "complete":
                    self._complete(wanted["number"], wanted["code"], wanted["at"])
                if wanted is not None and wanted["do"] == "run" and not self._run(wanted["code"], **{name: wanted.get(name) for name in ("profile", "file", "debug")}):
                    break
        except _Ended:
            return
        self._say("died")

    def _next(self, seconds):
        try:
            wanted = self._asked.get(timeout=seconds) if seconds else self._asked.get_nowait()
        except queue.Empty:
            return None
        if wanted is None:
            raise _Ended
        return wanted

    def _run(self, code, profile=None, file=None, debug=None):
        """False when the kernel ends first."""
        if self._can_note and (file or "") != self._file:
            self._aside(_IN_FILE % (_OURS, file) if file else _IN_NO_FILE)
            self._file = file or ""
        if debug and (why := self._aside(_DEBUGGED % debug) if self._can_note else "only a Python can be debugged"):
            self._say("undebugged", why=why)
            self._say("done")
            return True
        noted = profile and self._can_note
        if noted:
            self._aside(_NOTE % {"path": _SAMPLER, "out": profile})
        sent = self._client.execute(code, allow_stdin=True)
        self._remember(sent)
        self._waits_for_answer = False
        while True:
            self._obey(self._next(0))
            self._pass_on_question(sent)
            try:
                message = self._client.get_iopub_msg(timeout=_TURN_SECONDS)
            except queue.Empty:
                # A flood of outputs can lose the message that says the end: the reply says it too.
                if self._replied(sent) is not None:
                    break
                if not self._manager.is_alive():
                    return False
                continue
            if message["parent_header"].get("msg_id") != sent:
                self._pass_on_late(message)
            elif self._pass_on(message["msg_type"], message["content"]):
                break
        if noted:
            self._aside(_NOTED)
        if debug:
            self._aside(_LEFT)
        self._say("done")
        return True

    def _remember(self, sent):
        self._ran += 1
        self._runs[sent] = self._ran
        if len(self._runs) > _MOST_RUNS:
            del self._runs[next(iter(self._runs))]

    def _hear_late(self):
        """What came while no cell runs. A thread that prints without end does not keep Candide waiting."""
        for _ in range(_MOST_RUNS):
            try:
                self._pass_on_late(self._client.get_iopub_msg(timeout=0))
            except queue.Empty:
                return

    def _pass_on_late(self, message):
        """From a thread of a cell that has ended, when it is known which."""
        kind, content = message["msg_type"], message["content"]
        run = self._runs.get(message["parent_header"].get("msg_id"))
        if run is None:
            return
        if kind == "update_display_data" and _display_of(content):
            self._pass_on(kind, content)
        elif kind in _LATE:
            self._say("late", run=run, output=_output(kind, content))

    def _aside(self, code):
        """Runs what is no cell: it has no number and nothing of it shows. Why it failed, if it did."""
        reply = self._reply_to(code)
        return "%s: %s" % (reply.get("ename"), reply.get("evalue")) if reply.get("status") == "error" else ""

    def _tell(self, number, code):
        if not self._can_note:
            return self._say("told", number=number, why="only a Python kernel says it")
        given = self._reply_to("", {"it": code}).get("user_expressions", {}).get("it", {})
        if given.get("status") == "ok":
            self._say("told", number=number, text=str(ast.literal_eval(given["data"]["text/plain"])))
        else:
            self._say("told", number=number, why="%s: %s" % (given.get("ename", "no answer"), given.get("evalue", "")))

    def _complete(self, number, code, at):
        given = self._reply(self._client.complete(code, at))
        names = given.get("matches", [])[:_MOST_NAMES]
        said = {(each.get("text"), each.get("start")): each.get("type") for each in given.get("metadata", {}).get("_jupyter_types_experimental", [])}
        start, end = given.get("cursor_start", at), given.get("cursor_end", at)
        self._say("told", number=number, text=json.dumps({"names": names, "types": [said.get((name, start)) for name in names], "start": start, "end": end}))

    def _reply_to(self, code, expressions=None):
        return self._reply(self._client.execute(code, silent=True, store_history=False, allow_stdin=False, user_expressions=expressions))

    def _reply(self, sent):
        while self._manager.is_alive():
            self._obey(self._next(0))
            if (reply := self._replied(sent, _TURN_SECONDS)) is not None:
                return reply
        return {}

    def _obey(self, wanted):
        if wanted is None:
            return
        if wanted["do"] == "answer" and self._waits_for_answer:
            self._client.input(wanted["text"])
        elif wanted["do"] == "interrupt":
            self._manager.interrupt_kernel()
        elif wanted["do"] == "complete":  # a cell runs, or another question: the caret is elsewhere by then
            self._say("told", number=wanted["number"], why="the kernel is busy")
            return
        elif wanted["do"] in ("run", "ask"):
            self._held.append(wanted)
            return
        self._waits_for_answer = False

    def _pass_on_question(self, sent):
        try:
            message = self._client.get_stdin_msg(timeout=0)
        except queue.Empty:
            return
        if message["msg_type"] == "input_request" and message["parent_header"].get("msg_id") == sent:
            self._waits_for_answer = True
            content = message["content"]
            self._say("ask", prompt=str(content.get("prompt", "")), password=bool(content.get("password")))

    def _replied(self, sent, seconds=0):
        """What the kernel says of it once it has ended."""
        while True:
            try:
                reply = self._client.get_shell_msg(timeout=seconds)
            except queue.Empty:
                return None
            if reply["parent_header"].get("msg_id") == sent:
                return reply.get("content") or {}

    def _pass_on(self, kind, content):
        """True when this message says that the code has ended."""
        if kind == "execute_input":
            self._say("count", count=content.get("execution_count"))
        elif kind == "clear_output":
            self._say("clear", wait=bool(content.get("wait")))
        elif kind == "update_display_data" and _display_of(content):
            self._say("update", display=_display_of(content), output=_output("display_data", content))
        elif kind in _OUTPUTS:
            named = {"display": _display_of(content)} if _display_of(content) else {}
            self._say("output", output=_output(kind, content), **named)
        return kind == "status" and content.get("execution_state") == "idle"


def _output(kind, content):
    return dict({key: content.get(key) for key in _OUTPUTS[kind]}, output_type=kind)


def _display_of(content):
    """The name it is drawn again by, empty without one."""
    transient = content.get("transient")
    name = transient.get("display_id") if isinstance(transient, dict) else None
    return name if isinstance(name, str) else ""


if __name__ == "__main__":
    main()
