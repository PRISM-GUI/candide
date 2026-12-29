# The release after Candide 0.0.14

Not released yet.

## Bugs

- **An agent that stops says why again.** In a fresh installation of 0.0.14, the window told "Agent exited (code 1)" and nothing of what the
  agent had said, that it is not logged in for example, or that it is not installed on the other machine.
- **A project with a Makefile and a `justfile`** was taken for one of just in an installation of 0.0.14, so its programs and tests were not
  known. It is Make's again.
- **A project that asks for yarn 2 or later has its packages installed.** A `package.json` that says `"packageManager": "yarn@4.6.0"` is
  installed by that yarn, which Candide brings for itself from npm's `@yarnpkg/cli-dist`, one place of its own for each version, instead of
  yarn 1, which refused such a project. Its scripts run with that yarn too, and before it is installed they say it is not installed rather
  than start another yarn. A project that names a `yarnPath` keeps the yarn that hands over to it, as before, also in a folder below.
