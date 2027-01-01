# Git and GitHub

## Git

See what you changed, and commit it.

![The Git panel lists two changed files; the difference of the first is open, with Stage and Discard above each change](../pictures/git-changes.png)

1. Open the Git panel, on the right. Its Changes tab lists the files you changed.
2. Double-click one: its difference opens in a tab. Lines you added are green, lines you removed are red.
3. To commit only a part, click "Stage" above a change.
4. Write a message and press the commit button. With nothing staged, it commits every change.
5. The buttons at the top pull and push. A click on the branch's name lists the branches, and makes new ones.

In the editor, a bar beside the line numbers marks the lines you changed.

### A link to the lines on GitHub

A right click > "Copy GitHub Link" copies the address of the selected lines, at the last commit GitHub
has. It goes on showing the same lines when the file changes.

### When the project's hooks refuse a commit

A commit that the project's own hooks refuse is not lost in the status bar: all they said is in the Run
panel, and what they found is in the Problems, on their lines. Your message stays in its box, and
nothing is staged that was not before.

A project that has a `.pre-commit-config.yaml` but no hook in this copy is offered to have each commit
checked, and [pre-commit](https://pre-commit.com) is written into its `.git/hooks/pre-commit`.
Git > Check the Changes as a Commit runs the same checks without committing: on the files changed since
the last commit, or on every file of the project.

### Workflows checked as you type

The workflows in `.github/workflows` are read as you type:
[actionlint](https://github.com/rhysd/actionlint) underlines what is wrong in them, and lists it in the
Problems panel, before the workflow is pushed. Candide offers to install it for itself the first time
such a file is opened.

It says a key that does not exist, an input an action does not have, a `needs:` of no job, a runner's
name it does not know. In a trusted folder it also follows the project's `.github/actionlint.yaml`, and
reads its own actions and the scripts of the steps.

### Part of a file

In a file's diff, "Stage" and "Discard" stand above each change; a right click, or Ctrl+Alt+A and
Ctrl+Alt+Z, does it for the selected lines. A notebook goes cell by cell.

### The last commit and its message

- **The last commit.** The "…" menu of the Changes tab amends it (its message comes back in the box) or
  undoes it. When the server has it already, Candide asks first, and the next push asks before it
  replaces it there.
- **Its message.** "Ask an agent for the message…", in the same menu: the agent reads what is staged and
  how the last commits are written, and its message comes in the box. You read it and commit; what you
  typed there meanwhile stays.

### Conflicts

When you and somebody else changed the same lines, choose what stays.

![A merge with a conflict: above the two versions of a line, "Take yours", "Take theirs", "Take both" and "Ask an agent…"](../pictures/git-conflict.png)

- **In a file.** Files with conflicts are the first rows of the Changes tab. In the editor, each has "Take yours",
  "Take theirs", "Take both" and "Ask an agent…" above it, with the branches' names, the right way round
  in a rebase too; Alt+F5 goes to the next one. A line above the changes says what is under way (a
  merge, a rebase and how far it is), with Continue, Skip and Abort.
- **A notebook.** A notebook has "Merge cell by cell": what each side changed, moved or ran again comes
  together, and only a cell that both changed asks which text to keep, or an agent to solve that one. It
  is merged cell by cell; when both sides changed its kernel or a cell's tags, it says whose were kept,
  and "Take the Other Side" swaps them.

### Taking it back

After a branch is deleted, merged or reset, or commits are joined, moved or amended, "Take back" is the
first item of the pane's "…" menu. What throws away lines (Discard, Drop, Abort, a hard reset) puts the
files in the local history first, and says which ones it cannot keep.

### Branches

A click on the branch's name lists them; a right click on one merges it into yours, rebases yours onto
it, renames it or deletes it. Commits that are nowhere else are counted before they go, and the server's
branch has a question of its own. When you and the server both have new commits, a pull asks: merge or
rebase, this time or always in this project.

### Submodules

A project may keep others inside of it, which a clone leaves empty. One line above the files offers to
fetch them, and after a pull or a change of branch, to move them to the commit the project now asks for.
A submodule where you work is left alone.

### Setting changes aside

"Set changes aside…" in the "…" menu puts them away with a name (git's stash); they stay in the list, to
look at, take back or drop. When they are in the way of a checkout, one line offers to carry them along.

### Who wrote this line

The status bar says it for the caret's line; a click opens the commit in the History tab.
"View > In the Editor > Who Wrote Each Line" says it for all of them, left of the line numbers.

### From an older commit

A right click in the History tab copies it to your branch, undoes it with a new commit, tags it, or
resets the branch to it. One on a commit with a tag pushes the tag or deletes it; "Push all tags…" is in
the "…" menu.

## History

See who changed what, and when.

![The History tab: the commits of two branches as a graph, and the chosen one with its message, its author and its file](../pictures/git-history.png)

Open the Git panel's second tab, History. Click a commit to read its message, and double-click one of its files to see what changed there.

It shows the project's commits as a graph of its
branches, at once on 100,000 commits, with a search over all of them. The chosen commit shows its
message and files.

Right-click a commit to see its diff, check it out, start a branch there or ask an agent about it. A
right click on a file gives its own history, through its renames.

### Changing an older commit

"Change this commit…" in the commit's right-click menu gives an older commit another message, joins it
with the one before it, moves it by one or takes it out of the branch; it says so first when the server
has it already. To join several, "Mark" one, then right-click the other end.

### Going to a day, week or month

A click on the bar over time above the list goes to that day, week or month. So does a date typed in the
search (`2025-11`, `2025-11-03`), then Enter.

### The history of a file or of lines

For one file or for the lines you selected ("History of these lines"), it says how many commits changed
them and who made them.

Agents: `git.churn` gives an agent that count and those authors.

## Start window

To clone a repository, use "Clone from GitHub…": it lists the repositories you can work on, last pushed
first. Type to search them, or type `owner/name` or any git address. The clone opens when it is done,
and Candide asks whether you trust it, even inside a folder you trust.

## The GitHub panel

To work with the issues and pull requests of a GitHub remote, open the GitHub panel. It lists, checks out
and opens pull requests, through `gh`. In a trusted folder that has a GitHub remote, it lists the open
issues or pull requests.

Double-click one to read it with its comments, write a comment, or check a pull request out. The + makes
a new issue or a new pull request, its title and text taken from the commits of the branch. The panel
offers only what works while `gh` is missing or not logged in.

## Reviewing a pull request

To review a pull request, "Review…" on its tab opens the review: the files on the left, the changes of
one file in the middle, what was said on the right. Lines that did not change are folded, a click shows
them; the words that changed in a line stand out. Put the caret on a line, or select several, and write
your comment on the right.

### Files that are not text

A file that is not text shows what it was beside what it is: its size, and the picture when it is one. A
notebook shows the lines of its cells, and says when only results changed or a cell was moved.

### Moving through the review

"Next file" (Ctrl+Alt+N) marks the file as seen and opens the next one you have not seen. Alt+F5 goes to
the next change, Alt+F8 to the next conversation.

### Your own changes

Read your own changes once more before you commit them.

![The review of two changed files: the files on the left, the changed lines in the middle, and room for a comment on the right](../pictures/git-review.png)

"Git > Review Uncommitted Changes" (Ctrl+Alt+G) and "Review Branch" show your own changes as a pull request.
Both follow the files as you or an agent save them.

### What stays on this computer

Your comments and what you saw stay on this computer until "Submit…" sends the comments all at once,
with a comment, an approval or a request for changes. Nothing is checked out: your own files do not
move. In a narrow window, "Git > Conversation Below or Beside" puts what was said under the changes.

### An agent in the review

"Ask an agent" in the review starts an agent that reads the change, orders its files and points at the
lines that deserve your attention. Its remarks show on their lines, and on the right with a box to
answer; "Ask the agent" begins a conversation on any line of the file.

"Resolve" closes one. The conversations stay on this computer: only what you "Add to my review" goes to
GitHub.

## CI runs

To see the CI runs, open the panel's "CI" tab. A run opens with the log of its failed jobs, then its jobs
and errors: click an error to go to its line.

Those errors also show in the Problems panel, for files that have not changed since. "Rerun failed jobs"
asks GitHub to run them again.

## Releases

To see the releases, open the fourth list. A release opens with its notes, its files and how often each
was downloaded, and its tag's CI runs.

## What agents know of GitHub

Agents: in a trusted folder on GitHub, they can read the open issues and pull requests, a discussion,
the CI runs and the log of a failed one. They get it as quoted text, marked as written by others, and
these tools change nothing on GitHub.

## From an issue to a pull request

To turn an issue into a pull request, "Give to an agent…" on the issue starts an agent in its own
worktree, with the issue as its prompt. Anyone can write an issue, so its text is given as a quote and
auto-approve starts off: look at what the agent asks to run. When you like the result, "Pull request…" in
the session's ⋯ menu lists the files, then commits, pushes and opens a pull request that closes the issue.

### On a pull request

On a pull request, a right click has the same. The agent is asked to do what the repository's owner,
members and collaborators wrote there; what anyone else wrote is given as information only.

## From a failed CI run to its repair

To repair a failed run, "Give to an agent…" in a failed run's tab does the same with the run's log: the
agent looks for the cause in its own worktree. The log is a quote too, since a pull request can print
anything in it.
