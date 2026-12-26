"""A sentence in a panel that has nothing to show yet: what will be there, and what brings it."""

import prism

BUILD = "What a build prints shows here: Build > Build."
OUTPUT = "What tools print while Candide installs or sets up something shows here."
RUN = "What a program or the tests print shows here: Run > Run File starts the file you see."
RUN_TARGET = "What a program or the tests print shows here: Run > Run Target\u2026 starts one of the project's."
PROBLEMS = "No problem is known. Errors and warnings from builds, tests, checks and the language servers show here."
SEARCH = "Lines of the project's files with the words typed above show here. A double click opens one."
SCRIPTING = 'Python inside Candide, to script it: core is the open project, run("tests.run") does a command.'
DEBUG = "Nothing is debugged. A click beside a line's number puts a breakpoint; Debug > Debug File starts the file you see."
DEBUG_CONSOLE = "What a debugged program prints shows here. Once it is stopped, the line below reads and changes its variables."
VARIABLES = "What a script run by its cells, a notebook or the console has in memory is listed here once a cell has run."
SYMBOLS = "Who uses a name, and what it uses: right-click one in the editor, then Show in symbol graph."
TERMINAL = "No shell is open: + starts one in the project's folder."


class Hint(prism.Model):
    shown = prism.field(True)
    text = prism.label("", wrap=True)

    def __init__(self, text: str):
        super().__init__()
        self.text.value = text

    def build(self, vb) -> None:
        vb.visible_if(self.shown, lambda: vb.widget(self.text))

    def show(self, on: bool) -> None:
        if self.shown.value != on:
            self.shown.value = on
