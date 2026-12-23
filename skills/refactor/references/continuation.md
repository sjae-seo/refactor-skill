# Continue a large refactor across sessions and PRs

Use these templates when a cleanup will take more than one session or more than one PR. In review mode, such a proposal ends with a filled draft of the status file and the next-session prompt, so the first implementation session can start from them. Keep the files in the notes location the repository guidance names. When there is none, use `~/refactor-notes/<repo>/<area>/` and write that path in the first line of the proposal so the next session finds it. In review mode only name that path: do not create the folder, and put both drafts at the end of the proposal. Put the files inside the target repository only when its guidance says plans live there. Fill every placeholder. Write "none" rather than leaving one blank.

## Files to keep

| File | Holds | Update when |
| --- | --- | --- |
| Plan | Baseline commit, the slice table (ID, action and effect, reading scope before → after, files, complexity, order, checks), keep rows with reopen conditions | The plan changes or a slice is dropped |
| Status | Where things stand now: one row per slice with branch, commits, checks, PR state, plus a dated log | After every slice, push, merge or rebase |
| Next-session prompt | The first message for a fresh session. Keep ONE file at a fixed path and overwrite it; delete or mark older prompts so the same fact never lives in two hand-over files | Before you stop a session |
| Decisions | Behavior decisions and accepted exceptions, each with the reason and the reopen condition | When the owner decides |

Keep raw tool outputs (scores, scans, counts) next to the plan, not in a scratch directory that gets cleared. Every number in the plan names the command or the path:line it came from.

When you re-plan, carry every earlier item over with its state. Bugs and behavior questions found during the work go in the plan's "found, not fixed" list with a reproduction or the missing reproduction. A refactor slice never fixes one quietly.

## Status file template

```markdown
# <area> refactor: status

Goal: <one sentence: which maintenance tasks get cheaper>
Baseline: <repo> <commit> (harness recorded: <command>, <N> scenarios, self-replay identical: yes/no)
Tests: changed lines <x>% · branches <y>% at <commit> (<command>); before-and-after tests pass on the baseline: yes/no; break list: <path>
Combined local branch: <branch> at <commit> = <base> + <layers>. Last full check: <command> → <result> on <commit>
Push and merge permission: <what the owner allowed, in their words, with the date>
Do not touch: <shared services, files, branches>

## Now
- Next single step: <one action>
- Blocked by: <decision or check, or "none">

## Slices
| ID | Branch · worktree | Commits | Checks (command → result) | PR | State |
| --- | --- | --- | --- | --- | --- |

## Layers (commits of one PR unless the plan says otherwise; lowest first)
| Layer | Branches | Depends on | State |
| --- | --- | --- | --- |

## Found, not fixed
| ID | What | Where (path:line) | Reproduction or missing reproduction | Waiting for |
| --- | --- | --- | --- | --- |

## Log
- <date time>: <what happened, commit, result>
```

## Combined branch and layers

1. Do every slice on its own branch from the right lower layer. Cherry-pick or merge them all into one combined local branch. Run the full checks there.
2. Order the PR branches into layers by git ancestry. A branch built on another one sits above it.
3. Before opening the first PR, replay the layers on the base and diff the result against the combined branch: `RUN stack_check <combined> <base> <branch>... [--pick]` (`RUN` as in the skill's Tools section). Exit 0 means the layers add up to what you checked. A "+" file means a fix that lives only on the combined branch. Move it into the right layer before you ship.
4. Ship related layers as one PR, one commit per layer. Every PR costs the team a separate review and a full CI run, so open a separate PR only when the reviewer, the deploy check or the unit you would revert really differs. Show the PR count and the reason for each split in the plan before you open anything. When there are still several PRs, open one at a time: open it, wait for checks, merge with permission, then rebase the next one on the new base and run its checks again.
5. When the base moves under you, rebuild the layers in one go: `RUN restack <new base> <branch>... [--each "<check command>"]`. It cherry-picks layer by layer in a throwaway worktree, writes `restack/<branch>` branches, runs your check after each layer, stops at the first conflict (layer and files named, nothing resolved for you), and ends with a `stack_check.py` line and a range-diff line.

## Next-session prompt template

Paste the block below as the first message of the new session. Start the session inside the combined branch's worktree.

```text
Continue the <area> refactor. Goal: <outcome and deadline>.

Read first, in this order and only the named sections:
1. <status file> — "Now", then the newest log lines
2. <plan file> — the slices still open: <IDs>
3. <analysis files that the open slices depend on>
4. The refactor skill and its structure-judgment reference

State now:
- Base moved? <what merged since the last session>. First step: run stack_check.py and rebase if needed.
- Combined branch: <branch> at <commit>, worktree <path>.
- Last full check: <result>, or why it is stale.

Do in this order (local commits only unless told otherwise):
1. <slice IDs and one line each>
2. <decisions to ask the owner, each with one line "what changes for users">

Rules:
- Push, PR and merge permission: <exact current permission>.
- Shared test services: <names and ports>. Never start, stop or restart them. Copy this line into every agent brief.
- Test runner: <the repository's runner>. Full lanes only at the base and the last commit.
- Tests: every slice adds unit tests for what it created, keeps the before-and-after tests passing on the baseline, and reports changed-line coverage (refactor skill, tests reference).
- Secrets: never read <secret paths>; never print the environment.
- After each slice: one status row, one log line.
```

## Where decisions go

- A behavior decision or accepted exception goes in the decisions file the repository guidance names, with the owner's words, the reason and the reopen condition. Link it from the plan row.
- A slice dropped by decision stays in the plan as a keep row with that link.
- The status file only points to decisions. It never restates them.

## Re-plan with the owner

After a round of slices, the waiting, deferred and "won't do" rows pile up, and the owner often wants to go through them before the next round.

- **Scope first, no edits.** Do not change code while rows are still being discussed. Take them one at a time in the owner's order, and record a decision for each before opening the next.
- **Re-check each old reason against the code now.** Reasons go stale: a "won't do, unused" row turned out to be used through an import alias, so its reason was wrong.
- For each row give: what it is (where it is used, one example), the earlier reason, root fix and smallest fix with sizes, why the current behavior exists, who notices (live customers, the API spec), and the decision needed. The `logic-check` skill has the method for the last three.
- **"Won't do" is not "done".** Count it apart on the tracker. Re-open it when its reason was wrong or doing it is cheap and simplifies the code. When the only reason for "later" was size, and the change is the right direction for a little-used feature, propose doing it now.
- A question that belongs to product or another team leaves the refactor plan, with a reopen condition.
- Update the plan and the tracker in the same turn.
- **Before the next round, clean up** the merged branches and worktrees after checking them with `branch_leftovers.py`.
