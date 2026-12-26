"""Speaks as notebook_helper/candide_kernel.py does, without Jupyter: runs a cell with exec. `die()` ends it at once,
`show(mime, data, name)` displays, `again(mime, data, name)` draws it again, `late(run, text)` prints for a cell that has ended, `clear(wait)` clears, `input` and `getpass`
ask; a cell that is profiled took half a second in `work`, a function of the first cell. `KERNEL` is the kernelspec it was given; a last line that is an expression is the result."""

import _thread
import ast
import contextlib
import json
import os
import queue
import sys
import threading
import time
import traceback
import types


class Out:
    def __init__(self, name):
        self.name = name

    def write(self, text):
        say("output", output={"output_type": "stream", "name": self.name, "text": text})

    def flush(self):
        pass


real = sys.stdout
answers = queue.Queue()


def say(what, **more):
    print(json.dumps({"say": what, **more}), file=real, flush=True)


def show(mime, data, name=None):
    output = {"output_type": "display_data", "data": {mime: data, "text/plain": "<shown>"}, "metadata": {}}
    say("output", output=output, **({"display": name} if name else {}))


def again(mime, data, name):
    say("update", display=name, output={"output_type": "display_data", "data": {mime: data, "text/plain": "<shown>"}, "metadata": {}})


def late(run, text):
    say("late", run=run, output={"output_type": "stream", "name": "stdout", "text": text})


def ask(prompt="", password=False):
    say("ask", prompt=prompt, password=password)
    while answers.empty():
        time.sleep(0.01)
    return answers.get()


def run(code, names, count):
    say("count", count=count)
    tree = ast.parse(code)
    last = tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
    exec(compile(tree, "cell", "exec"), names)
    value = None if last is None else eval(compile(ast.Expression(last.value), "cell", "eval"), names)
    if value is not None:
        say("output", output={"output_type": "execute_result", "data": {"text/plain": repr(value)}, "metadata": {}, "execution_count": count})


def tell(question, names, own):
    """As a kernel does, an expression between two cells."""
    shell = types.SimpleNamespace(user_ns=names, user_ns_hidden=own)
    try:
        say("told", number=question["number"], text=eval(question["code"], {"get_ipython": lambda: shell}))
    except Exception as error:
        say("told", number=question["number"], why=str(error))


def listen(asked):
    for line in sys.stdin:
        what = json.loads(line)
        if what["do"] == "interrupt":
            _thread.interrupt_main()
        elif what["do"] == "answer":
            answers.put(what["text"])
        elif what["do"] == "ask":
            asked.put((what, None))
        else:
            asked.put((what["code"], what.get("profile")))
    asked.put(None)


def main():
    asked = queue.Queue()
    threading.Thread(target=listen, args=(asked,), daemon=True).start()
    names = {
        "show": show, "again": again, "late": late, "input": ask, "getpass": lambda prompt: ask(prompt, True), "die": lambda: os._exit(3),
        "clear": lambda wait=False: say("clear", wait=wait), "KERNEL": json.loads(sys.argv[1]) if len(sys.argv) > 1 else None,
    }
    own = dict(names)
    say("ready")
    count = 0
    while (what := asked.get()) is not None:
        code, profile = what
        if isinstance(code, dict):
            tell(code, names, own)
            continue
        count += 1
        try:
            with contextlib.redirect_stdout(Out("stdout")), contextlib.redirect_stderr(Out("stderr")):
                run(code, names, count)
        except BaseException as error:
            told = traceback.format_exception_only(error)
            say("output", output={"output_type": "error", "ename": type(error).__name__, "evalue": str(error), "traceback": ["\x1b[31mTraceback\x1b[0m", *told]})
        if profile and code:
            with open(profile, "w", encoding="utf-8") as file:
                file.write(f"MainThread;<module> (In[{count}]:1);work (In[1]:2) 500000\n")
        say("done")


main()
