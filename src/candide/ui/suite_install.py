"""Getting the FPGA tools: the address, the size and the folder are shown, and nothing is downloaded before the yes."""

from __future__ import annotations

from candide.core import fpga_tools
from candide.core.fpga_tools import Release, megabytes, suite_dir


class SuiteInstall:
    """`w`: the window. `done()` runs once the tools are there."""

    def __init__(self, window, done) -> None:
        self.w = window
        self._done = done

    def ask(self) -> None:
        self.w.status.value = "Looking for the newest FPGA tools\u2026"
        future = self.w._installer.submit(fpga_tools.latest)
        future.add_done_callback(lambda done: self.w._post(lambda: self._found(done)))

    def _found(self, done) -> None:
        if done.exception() is not None:
            self.w.status.value = str(done.exception())
            return
        release = done.result()
        self.w.status.value = ""
        self.w._terminals.ask(
            f"Download the FPGA tools ({megabytes(release.size)}) from\n{release.url}\ninto {suite_dir()}?\n"
            "All your projects share them.",
            lambda: self._start(release),
        )

    def _start(self, release: Release) -> None:
        future = self.w._installer.submit(self._install, release)
        future.add_done_callback(lambda done: self.w._post(lambda: self._ended(done)))

    def _install(self, release: Release) -> None:  # the installer's thread
        output = self.w.core.output
        run = output.start(f"Download {release.url}", "build", suite_dir().parent)

        def said(text: str) -> None:
            output.write(run, [text])
            self.w._post(lambda: setattr(self.w.status, "value", f"FPGA tools: {text}"))

        try:
            fpga_tools.install(release, said, lambda: self.w._closed)
        except fpga_tools.DownloadError as error:
            output.finish(run, str(error), "error")
            raise
        output.finish(run, "done", "muted")

    def _ended(self, done) -> None:
        self.w.status.value = "The FPGA tools are installed" if done.exception() is None else str(done.exception())
        self._done()
