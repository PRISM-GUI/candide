"""Makes the notifier with macOS' own tools, shows a note, then runs it as macOS does after a click.
Needs only Python: what macOS does with a real click is for a person to try."""

import pathlib
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).parents[2] / "src"))
from candide.core import mac_notifier  # noqa: E402

with tempfile.TemporaryDirectory() as state:
    try:
        app = mac_notifier.made(pathlib.Path(state))
        if app is None:  # say why
            mac_notifier._run("osacompile", "-o", f"{state}/Candide.app", "-e", mac_notifier._SCRIPT)
            sys.exit("not made")
        subprocess.run(["codesign", "--verify", "--verbose", str(app)], check=True)
        note = mac_notifier.Note(app, "CI failed \u2013 d\u00e9mo", "tests")
        note.show()
        assert not note.clicked()
        subprocess.run([mac_notifier._program(app)], check=True, capture_output=True, timeout=60)
        assert note.clicked(), "the click was not told"
    except subprocess.CalledProcessError as error:
        sys.exit(f"{error}\n{(error.stderr or b'').decode(errors='replace')}")
print("made, shown, clicked")
