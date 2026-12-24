"""Runs in the project's own Python (`python -I candide_kernel.py`): starts that Python's Jupyter kernel in the current
folder and speaks for it, one JSON object a line. Only the standard library and what ipykernel brings.

In:  {"do": "run", "code": "..."}, one at a time; {"do": "interrupt"}. The end of the input ends the kernel.
Out: {"say": ...}: ready, missing (package), failed (why), count (count), output (output), clear (wait), done, died.
"""

import json
import os
import queue
import sys
import threading

_READY_SECONDS = 60
_TURN_SECONDS = 0.2
_MOST_OF_A_MESSAGE = 24_000_000  # characters; Candide reads no longer line
_OUTPUTS = {
    "stream": ("name", "text"),
    "display_data": ("data", "metadata"),
    "execute_result": ("data", "execution_count", "metadata"),
    "error": ("ename", "evalue", "traceback"),
}


def main():
    say = _speaker()
    try:
        import ipykernel  # noqa: F401
        from jupyter_client.kernelspec import KernelSpecManager
        from jupyter_client.manager import KernelManager
    except ImportError as error:
        return say("missing", package=error.name or "ipykernel", why=str(error))
    # Without folders to look in, python3 is this Python's own kernel: a kernelspec file could name any program.
    manager = KernelManager(kernel_name="python3", kernel_spec_manager=KernelSpecManager(kernel_dirs=[]))
    try:
        manager.start_kernel(cwd=os.getcwd())
        client = manager.client()
        client.start_channels()
        client.wait_for_ready(timeout=_READY_SECONDS)
        say("ready")
        _Conversation(manager, client, _asked(), say).go_on()
    except Exception as error:
        say("failed", why="%s: %s" % (type(error).__name__, error))
    finally:
        if manager.has_kernel:
            manager.shutdown_kernel(now=True)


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
    def __init__(self, manager, client, asked, say):
        self._manager, self._client, self._asked, self._say = manager, client, asked, say

    def go_on(self):
        try:
            while self._manager.is_alive():
                wanted = self._next(1)
                if wanted is not None and wanted["do"] == "run" and not self._run(wanted["code"]):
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

    def _run(self, code):
        """False when the kernel ends first."""
        sent = self._client.execute(code, allow_stdin=False)
        while True:
            wanted = self._next(0)
            if wanted is not None and wanted["do"] == "interrupt":
                self._manager.interrupt_kernel()
            try:
                message = self._client.get_iopub_msg(timeout=_TURN_SECONDS)
            except queue.Empty:
                # A flood of outputs can lose the message that says the end: the reply says it too.
                if self._replied(sent):
                    break
                if not self._manager.is_alive():
                    return False
                continue
            if message["parent_header"].get("msg_id") == sent and self._pass_on(message["msg_type"], message["content"]):
                break
        self._say("done")
        return True

    def _replied(self, sent):
        while True:
            try:
                reply = self._client.get_shell_msg(timeout=0)
            except queue.Empty:
                return False
            if reply["parent_header"].get("msg_id") == sent:
                return True

    def _pass_on(self, kind, content):
        """True when this message says that the code has ended."""
        if kind == "execute_input":
            self._say("count", count=content.get("execution_count"))
        elif kind == "clear_output":
            self._say("clear", wait=bool(content.get("wait")))
        elif kind in _OUTPUTS:
            self._say("output", output=dict({key: content.get(key) for key in _OUTPUTS[kind]}, output_type=kind))
        return kind == "status" and content.get("execution_state") == "idle"


if __name__ == "__main__":
    main()
