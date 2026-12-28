"""Runs pytest in each of the folders where the tests of a project have to run apart (a `tests` package each), one after
another, as one run: `python candide_places.py FILE`, FILE being a JSON file that says what runs and where.

Runs in the project's Python, whatever it has: only the standard library here, and its own folder is Candide's, so nothing
of the project can be imported in its place. Candide starts it in a process group of its own (core/process_group.py): the
pytest running when it is stopped is in that group, so it is stopped too.
"""

import json
import os
import subprocess
import sys

OUT_OF_TESTS = (0, 5)  # pytest's 5: no test in that folder
INTERRUPTED = 2


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")  # as Candide reads it: on Windows a pipe has the encoding of the country
    plan = _plan(argv[1])
    codes = []
    for place in plan["places"]:
        print("\n── {} ──".format(place.get("folder") or "."), flush=True)
        code = _ask(plan, place)
        codes.append(code)
        if code == INTERRUPTED or code < 0:
            break
    return _ended(codes)


def _plan(path):
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def _ask(plan, place):
    """Runs what this place runs, in its folder, with what it adds to the environment; gives its code."""
    environment = dict(os.environ)
    environment.update(place.get("env") or {})
    folder = os.path.join(plan["root"], place.get("folder") or "")
    return subprocess.call([*plan["argv"], *(place.get("arguments") or [])], cwd=folder, env=environment)


def _ended(codes):
    """The run's code: that of the first place that failed; else 0 when some place found tests, else 5."""
    for code in codes:
        if code not in OUT_OF_TESTS:
            return 1 if code < 0 else code
    return 0 if 0 in codes else 5


if __name__ == "__main__":
    sys.exit(main(sys.argv))
