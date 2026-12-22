# GitHub in Candide

Approved by the user on 2026-12-22. Everything goes through the `gh` command line: the user is already
signed in there, and Candide never sees a password or a token.

## Built first
- **Start window, "Clone from GitHub…":** the user's repositories (own, shared and organisations'), last
  pushed first, searched by typing. An `owner/name` or any git address can be typed instead. The parent
  folder starts as the last opened folder's. The clone opens like any folder: untrusted, so Candide asks.
- **GitHub panel**, for a trusted folder with a GitHub remote: issues or pull requests, a filter, "Mine",
  a new issue. An entry opens in a tab: description, comments, checks, a comment box, the browser link,
  and Check out for a pull request.
- **An issue to an agent:** the new-session popup opens with the worktree chosen, and the issue goes as the
  first prompt. A worktree session's menu gets "Pull request…": it commits what is left, and the form is
  filled in with the issue's title and `Closes #N`.
- **Reviewing a pull request:** its commits are fetched as objects, never checked out, so no file, branch or
  program of the user's is touched. A read-only tab per file shows the changes and comments; the user's own
  comments wait in the user's settings (a project could ship its own) and go out as one review, of the version
  they were written on.
- **CI runs:** the newest runs, and a tab per run with what failed. An error joins the Problems panel only when its
  file is as it was for that run: otherwise its line has moved.

## Rules
- Anyone can write an issue. Its text is quoted line by line in the prompt and announced as someone else's
  words, and auto-approve starts off.
- The agent gets the text the tab shows, word for word: Markdown has many ways to hide text from a reader.
- A clone needs its own answer to the trust question, even inside a trusted folder or where a trusted one was.
- The pull request form lists every file it publishes, the user's own unpushed commits included; if anything
  changed since, it must be opened again.
- Trusting a folder opens it again when that loses nothing: agents and plugins start with the folder.
- Links in an issue open in the browser only when they are http(s). Images show their alt text: nothing is
  fetched.
- Nothing is written to GitHub without a click on Comment, Create or New issue.

## Approaches
- `gh` (chosen): no sign-in to build, and the pull requests use it already. It must be installed.
- GitHub's web API with a token of our own: no `gh` needed, but a sign-in and a secret to keep.

## Next
1. `#123` completes issues in the agent prompt.
2. Releases: the tag, its jobs, its files.
