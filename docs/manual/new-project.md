# New Project

"File > New Project…" and the "New Project…" button on the Start panel make a project from a template.
Candide uses Copier for this.

The list holds a C++ or C project built with Meson, a Python package, a Rust crate, a Fortran project built with Meson, TypeScript for Node, an FPGA module, a blinking LED for an FPGA or a microcontroller board, and two PRISM templates: a C++ app and a Python app.
It also lists the online templates you used before. Another template goes in the field below:
a git URL, `gh:owner/repo`, `gl:owner/repo` or a local folder.

Candide then shows the template's questions as a form, with the destination folder first.
The destination must not exist or be empty. The new project opens in a new window.
Until you trust a template, its form shows plain values; Copier fills in the rest.

A template can run commands on your computer. Candide asks before it runs one.
Only a shipped template, or one you trusted, makes the new folder a trusted folder.

The command `project.new(template, destination, answers)` does the same without the window.

"File > Update from Template" merges the template's newest release into a project made from one (`project.update` for agents). Your changes
stay; the Git panel shows what came, and nothing is committed.
It never trusts anything.
