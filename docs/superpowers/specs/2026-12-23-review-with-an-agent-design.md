# Reviewing a change with an agent

The user, 2026-12-23: "looking file per file at the diff (a nice clean diff view is mandatory) and the agent highlighting parts that he
wants me to focus with comments and being able to respond inside those comments and dialog with the agent". They left the design and the
order of work to Claude the same day ("don't wait for me"); to look at together once it runs.

## Why

A review by an agent alone gives a wall of text; a review by a person alone takes an hour to find the three lines that matter. Together:
the agent reads all, points, and answers; the person looks, asks, and decides.

## Goals

- One tab for the whole review: files, diff, conversation. Nothing floats over the code.
- The diff reads at a glance: unchanged code folded, removed lines in place, the words that changed marked in their line.
- The agent's comments arrive while one reads, at their lines. One answers there, and the agent answers there.
- One starts a conversation on any line oneself.
- What is worth telling the author becomes a comment of the GitHub review, in one click, in the user's name and only when they send it.
- It works without an agent (a plain good diff), and for a pull request, a local branch, or what is not committed.

## Not

- The agent never sends anything to GitHub, approves, or edits files as part of a review.
- No score, no summary nobody asked for, no comment on style a linter would make: the agent is told to point at few places.

## The tab

```
 #362 A list keeps its indent      3 of 13 seen      [Ask an agent]  [Submit (2)...]
 ------------------------------------------------------------------------------------
 v src/text          |  ... 160 unchanged lines ...          |  layout.cpp:163
   * layout.cpp    2 |  161  const float em = st.size;       |  agent - worth a look
     markdown.cpp  1 |  162  above = below = 0.f;            |  Half the column is a lot on a
   v view.cpp        | *163  const auto items = [&]...       |  narrow panel. Is it what you want?
 > tests             |     - out.indent = 1.5f * em * ...    |  you
                     |  169  out.indent = items(b.level+1);  |  why half and not a third?
                     |  ... 40 unchanged lines ...           |  [ answer ............ ]
```

- **Files**, left: a tree by folder, in the agent's reading order when it gave one, else by path. A mark on those with open comments, a tick
  on those seen. A file is seen when one goes on to the next with `Next file`, or ticks it.
- **Diff**, centre: the new text with removed lines in place, three lines around each change; a click on "... 160 unchanged lines ..."
  opens them. A mark in the margin and a tinted line where a conversation is; a click shows it.
- **Conversation**, right: the one at the caret or last clicked, as Markdown, a prompt under it, "Resolve", "Add to my review". With
  none: what the agent is doing, and how to begin one. Narrow windows put it under the diff.
- **Keys**: next and previous change, next and previous conversation, next file. In the menu and the palette, so they can be found.

## The agent

A session as any other (it shows in the Agents panel, its questions are asked as usual), in the project's folder, with commands:

- `change.files()`: what the review is about, each file with its lines added and removed, whether the user has seen it.
- `change.diff(path)`: a file's diff, numbered with the new version's lines. `change.text(path, first, last)`: the new version.
- `change.order(paths)`: the order to read them in.
- `change.comment(path, line, text, first=0, kind="look")`: begins a conversation; `kind`: look, question, problem.
- `change.answer(conversation, text)`, `change.resolve(conversation)`.

It is told: point at what a person has to judge, at most about ten places, most important first; say what to check and why, not what the
code does. What the user answers is sent to it at once, with the place and the conversation; when its turn ends without
`change.answer`, its last words are the answer, so nothing is lost. The change itself is data: its text is told apart as not the user's.

## Kept

In the user's settings, by repository and number (or branch): drafts and files seen by the window, conversations and the reading order by
the project itself (`plugins/change_review.py`), since an agent goes on when the tab or the window is closed. Each agent works on the
review it was started for, whichever is shown. A newer version keeps a conversation whose line, told apart by the two around it, is still
there; the others are "on an older version", listed and readable.

## Approaches

1. Conversations beside the diff (chosen): needs nothing new to type in, long answers have room, the diff stays clean.
2. Conversations between the lines, as GitHub does: closest to the user's words; long ones push the code away, and PRISM's text view cannot
   hold a widget. To try once 1 runs: the data and the commands are the same.
3. A tab per file, as today, with comments in a popup: what this replaces.

## Steps

1. PRISM: a text view that hides ranges of lines; changed words marked in a line. Done 2026-12-23.
2. The review tab for a pull request, without an agent; it replaces the tab per file. Done 2026-12-23.
3. Conversations and the agent. Built 2026-12-23; left: the layout of narrow windows.
4. Local branches and uncommitted changes. Done 2026-12-23: Review > Review Uncommitted Changes (Ctrl+Alt+G) and Review Branch, also in the
   Changes panel. The review follows the files as they are saved and the user stays at their line; no GitHub needed. The agent may edit
   there when asked to in a conversation.
