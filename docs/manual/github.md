# GitHub

Candide uses GitHub's own [`gh`](https://cli.github.com) program: install it and run `gh auth login`
once. Candide never sees your password or token.

## Start window

"Clone from GitHub…" lists the repositories you can work on, last pushed first. Type to
search them, or type `owner/name` or any git address. The clone opens when it is done, and Candide asks whether you trust it, even inside a folder you trust.

## The GitHub panel

In a trusted folder that has a GitHub remote, it lists the open issues or pull requests. Double-click
one to read it with its comments, write a comment, or check a pull request out. The + makes a new issue or a new pull request, its title and text taken from the commits of the branch.

## Reviewing a pull request

"Review…" on its tab opens the review: the files on the left, the changes of one
file in the middle, what was said on the right. Lines that did not change are folded, a click shows them; the words
that changed in a line stand out. A file that is not text shows what it was beside what it is: its size, and the picture when it is one. A notebook shows the lines of its cells, and says when only results changed or a cell was moved. Put the caret on a line, or select several, and write your comment on the right.
"Next file" (Ctrl+Alt+N) marks the file as seen and opens the next one you have not seen; Alt+F5 goes to the next
change, Alt+F8 to the next conversation. "Review > Review Uncommitted Changes" (Ctrl+Alt+G) and "Review Branch" show your own
changes the same way, and follow the files as you or an agent save them. Your comments and what you saw stay on this computer until "Submit…" sends the comments all at once, with a
comment, an approval or a request for changes. Nothing is checked out: your own files do not move. In a
narrow window, "Review > Conversation Below or Beside" puts what was said under the changes.

"Ask an agent" in the review starts an agent that reads the change, orders its files and points at the lines that
deserve your attention. Its remarks show on their lines, and on the right with a box to answer; "Ask the agent" begins
a conversation on any line of the file. "Resolve" closes one. The conversations stay on this computer: only what you
"Add to my review" goes to GitHub.

## CI runs

The panel's "CI" tab. A run opens with the log of its failed jobs, then its jobs and errors:
click an error to go to its line. Those errors also show in the Problems panel, for files that have not changed
since. "Rerun failed jobs" asks GitHub to run them again.

## Releases

The fourth list: a release opens with its notes, its files and how often each was downloaded, and
its tag's CI runs.

## What agents know of GitHub

In a trusted folder on GitHub, agents can read the open issues and pull requests, a
discussion, the CI runs and the log of a failed one. They get it as quoted text, marked as written by others, and
these tools change nothing on GitHub.

## From an issue to a pull request

"Give to an agent…" on an issue starts an agent in its own worktree with
the issue as its prompt. Anyone can write an issue, so its text is given as a quote and auto-approve starts
off: look at what the agent asks to run. When you like the result, "Pull request…" in the session's ⋯ menu
lists the files, then commits, pushes and opens a pull request that closes the issue.

On a pull request, a right click has the same. The agent is asked to do what the repository's owner, members and collaborators
wrote there; what anyone else wrote is given as information only.

## From a failed CI run to its repair

"Give to an agent…" in a failed run's tab does the same with the run's
log: the agent looks for the cause in its own worktree. The log is a quote too, since a pull request can print
anything in it.
