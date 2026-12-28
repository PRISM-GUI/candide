"""What pnpm 12 really says when it did not run the scripts of the packages it installed."""

import pytest

from candide.plugins.pnpm_scripts import held_back

SAID = """\
Packages: +60 (68% reused)
Error: ERR_PNPM_IGNORED_BUILDS

  \x1b[31m×\x1b[0m installing dependencies
  \u2570\u2500\u25b6 Ignored build scripts: @parcel/watcher@2.4.0, bcrypt@5.1.1,
  \u2502   sharp@0.34.5-rc.1, -x@1, !no@2
  help: Run "pnpm approve-builds" to pick which dependencies should be allowed to run scripts.
"""


MIXED = """\
Error: ERR_PNPM_IGNORED_BUILDS

  \u00d7 installing dependencies
  \u2570\u2500\u25b6 Ignored build scripts: sharp@0.34.5
  help: Run "pnpm approve-builds" to pick which dependencies should be allowed to run scripts.
\u2009ERR_PNPM_FETCH_404\u2009 GET https://registry.npmjs.org/no-such: Not Found - 404
"""


def test_the_packages_whose_scripts_did_not_run_are_named():
    assert held_back(SAID.splitlines()) == ("@parcel/watcher", "bcrypt", "sharp")
    assert held_back(SAID.splitlines()[:6]) == ("@parcel/watcher", "bcrypt", "sharp")


@pytest.mark.parametrize("said", ["", "Error: ERR_PNPM_OUTDATED_LOCKFILE", "Ignored build scripts: sharp@1", "Error: ERR_PNPM_IGNORED_BUILDS", MIXED])
def test_another_failure_names_none(said):
    assert held_back(said.splitlines()) == ()
