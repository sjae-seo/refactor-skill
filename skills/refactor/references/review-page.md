# One page for reviewers

Use this when a refactor spans many PRs and the team has to review it or follow its progress. The page answers three questions in this order: why do it and what do we gain, how far along is it and when does it stop, and what should a reviewer look at first. If the settings file names a reference page, copy that page and replace its content instead of starting from a blank file.

## Order

1. **Title as the conclusion.** Say what gets easier, for example "fix a feature by reading less, in one place, with the same result on every screen".
2. **Why and what we gain: three cards.** Each card holds one before → after number. Above the number, say what someone is doing when the number matters, such as "code you read to change the list API". Below it, give a reading people understand, such as "a fifth of it". Add one line on what was not measured.
3. **Process loop and stop condition.** Draw analyse → fix → find a new bug → back to analyse as a horizontal diagram with a return arrow. Each box opens to show what that step means for this work. State the goal that ends the loop.
4. **Three tabs.**
   - **Plan:** the remaining steps, in order.
   - **Bugs found and errors that go away:** group rows under grey category rows, which collapse on click, and indent the rows beneath them. Every row opens to the same fields: where, when, what happened, why, how it was fixed, limits, behavior change (before → after).
   - **What was done:** one row per kind of work: merge copies into one, split large files, delete unused code, fix behavior, behavior that changed during cleanup, tests only. Give the tests row the changed-line and branch coverage before → after. Give each row an example in terms of where the code is used, the gain, and a progress bar. The solid part of the bar is work deployed to production. The light part is merged but not yet deployed.
   - Mark the kind that changed behavior as "review first". Make it expand to its items. Each item lists where it is used, why it changed, the behavior change, what we gain, the risk, and where to look.

## Writing rules

- **Describe code by where it is used.** Name the screen, job or API that runs it first. Keep file and function names in collapsed evidence.
- **Give every behavior change and risk the original value.** Write "before: 1800 s on every deployment → after: 3600 s on one deployment" plus its effect, not "the timeout changes". Without the old value a reader cannot see why it is a risk.
- **Keep one item per line.** Do not chain examples with `·`. Break the line after each sentence.
- **Leave out request boxes** ("please review X") and internal steps that mean nothing to the reader, such as "merged to the main branch" or "local commit only". Progress lives in one place: the bar.
- **Check every count again against the live state** (PR list, deploy branches) right before sharing.

## How to build it

- **Get one row right first.** Agree on the first row of each section with the user before filling in the rest. A page generated all at once with thirty items came back as "too much text, no structure".
- **Measure before showing.** Measure at desktop and phone width with the HTML checker, and run the outbound marker check.

## Before-and-after flow pictures

To show how a refactor changed the flow (for a manager or the team), agree on which picture answers which reader question before drawing. Pictures that show a refactor's effect well:

- **Gathering picture:** a dependency graph before and after, requests on one side and rules on the other, so many lines into scattered copies become one line per rule.
- **Fan-in picture** for entry points: for example six ways in (create, edit, import, restore, two CSV paths), each with its own loop before and one shared writer after. Say that one request passes through only one of them.
- **Why it was scattered:** for each merged rule, where the copies lived (by feature, not by function name), which copies had already drifted apart, and where the split started (`git log -S`).
- **Code-change numbers:** files touched (code and tests), code lines before → after, files over the line before → after, lines added and removed, from a named base commit to the head, naming the PRs counted.

General rules for the page itself (titles, length, checks) come from the team's output guidance.
