# The release after Candide 0.0.14

Not released yet.

## Bugs

- **A project that asks for yarn 2 or later has its packages installed.** A `package.json` that says `"packageManager": "yarn@4.6.0"` is
  installed by that yarn, which Candide brings for itself from npm's `@yarnpkg/cli-dist`, one place of its own for each version, instead of
  yarn 1, which refused such a project. Its scripts run with that yarn too, and before it is installed they say it is not installed rather
  than start another yarn. A project that names a `yarnPath` keeps the yarn that hands over to it, as before, also in a folder below.
