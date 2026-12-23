---
name: logic-check
description: Check whether a code change, a plan or a whole feature area is logically clean — not whether tests pass, but whether following the logic shows state kept in two places, a new path, the same judgment made twice, different answers per entry point, or a removed behavior nobody can explain. Draws the decisions as trees before and after. Use when the user asks "논리적으로 깔끔해?", "논리 구조로 따라가면 문제 없어?", "상태를 여러 군데서 갖고 있지 않아?", "경로가 또 생기는 거야?", "트리로 보여 줘", "근원적인 해결은?", "판정이 너무 어렵게 나뉜 것 전수조사", or before pushing a behavior change, a bug fix or a large refactor PR. Read-only.
---

# Logic check

"Is it logically clean?" means: if I follow the logic, does anything break? Is the same state held in two places? Did a new path appear? Tests passing does not answer it. Answer it the same way every time.

## Where to use it

- **A change** (feature, bug fix, refactor slice or PR): when the user asks, and before asking to push or merge a change that touches behavior. Sections 1–4.
- **A plan,** before implementing: draw the tree the plan will produce and answer the same questions against it. Read the code the plan names; do not judge from the plan text alone.
- **A whole area** ("which rules here are hard to follow or split for no reason?"): section 5.
- **A refactor proposal** whose slice removes or merges behavior: the history check in section 4.

## 1. Draw the logic as a tree, before and after

- One tree per decision the change touches. The root is the input (the request, the saved item, the event). Each branch is one condition. Each leaf is what the user or caller gets.
- Draw the tree before and after side by side. Mark the branches that moved, merged or disappeared. When nothing changed for the user, say so under the tree.
- Use the user's words for leaves: "saved", "blocked, with the reason", "skipped silently". Keep function names in a collapsed evidence line with path:line.
- When the tree is longer after the change, say why in one line (a branch that used to be implicit is now explicit, or a new path really appeared).

## 2. Five questions, each answered with evidence

| Question | How to check |
| --- | --- |
| Is each piece of state owned in one place? | List every place that writes it (grep the writes, not the reads). Two writers that must stay in step is a finding. |
| Did the change add a path? | Count the entry points that reach the decision before and after. A new path needs a reason. |
| Is the same judgment computed in two places? | Grep the key expression. Two copies that can disagree is a finding, even when they agree today. |
| What happens on failure and on a partial answer, on every entry? | A table: one row per entry point, columns "fails", "answers partly", "times out". Different cells for the same question is a finding. A partial answer is not a failure unless the caller cannot use it: say what the caller gets. |
| Does a caller depend on the old shape? | Stored data, the API spec, exports and imports, background jobs. Say whether the API spec changes. |

Write "none" with what was checked when a question finds nothing.

## 3. Root fix or the smallest fix

When a finding has more than one fix, give both before choosing:

- **Root fix:** the change that removes the cause, for example one function that owns the rule. Its size in production and test files.
- **Smallest fix:** the change that stops the symptom. Its size, and what stays wrong.
- **Recommendation** with the reason. When the root fix is much bigger, offer a middle option: collect the copies into one function first, and leave the caller that needs a different reviewer for later.

## 4. Before removing a behavior, find out why it exists

- Read the history of the line: `git log -S '<key expression>' --reverse`, then the first commit's message, tests and PR. In one review a filter that looked accidental turned out to stop stale boosted items from bringing back products the conditions had removed; the first commit's test said so.
- When the behavior depends on stored data, count the rows that would change (read-only, with the owner's consent where production is involved).
- If neither history nor data explains it, say so and mark the removal as an intended behavior change, not as cleanup.

## 5. Whole-area audit

- Split the area into two or three parts (for example server placement rules, server conditions and checks, the editor screen) and give each to a read-only agent. Re-check the important findings in the code yourself and mark which ones you checked.
- Report in three groups:
  1. **Screen text that disagrees with behavior** (a button that says "not saved" but saves). These can be fixed without a product decision.
  2. **Rules that are hard by themselves,** such as several features acting on one item by different rules. Give a current-rules table (features × situations, each cell with path:line), one or two simpler models with what changes for users, and the decisions needed. Do not build it under this check.
  3. **The same question answered differently per path:** a table with questions as rows and entry points as columns.
- Name the few findings that are certain and cheap to fix first.

## Output

A logic-check block: the trees, the five answers, root versus smallest fix where it applies, and the history finding for anything removed (or the three audit groups). Short enough to read in one pass; long evidence in collapsed lines. The refactor skill has [a filled example](../refactor/examples/logic-check.md). Never edit code under this skill.
