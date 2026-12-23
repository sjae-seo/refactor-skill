# Structure judgment: what to cut, what to merge, in what order

Read this when you choose candidates and before you move code. It answers: which target, what shape of problem, how to split or merge it, in what order, when to stop, how to prove nothing changed, how to ship, and how to keep going across sessions. The split and review lines and the test runner for each repository come from the repository guidance or the company settings file. When neither sets them, use the tools' default split line of 10,000 tokens and no review line, pass `--limit 10000` to the check tools (`refactor_check_py.py` skips the size check without it, `refactor_check.py` uses 2,000), and say in the proposal that the line is a default, not a team rule. The examples below are simplified illustrations, not targets for another codebase.

Splitting and merging carry equal weight. A big file is one problem. The same rule written three times, the same flow built three ways, and one job scattered over nine tiny files are the others, and they cause more bugs.

## 1. Pick the target

- **Start from a maintenance task, not a size list.** Name a real change ("add one more placement rule", "add one more shop alias", "change how a condition becomes a query"). List the files someone must open to understand and make that change, count each path once, and sum their size. That reading scope, before and after, is the measure. Without a token counter, count lines the same way on both sides. File size, 90-day change count and fan-in find candidates. They do not decide. Structure scores (modularity, propagation cost, cycles, unreachable files, hotspots, fan-in) rank what to look at first and how careful to be; the action still comes from this file.
- **When the reading scope grows, justify it** (the place to look became clear, a duplicated rule went away). If the feature's location and rules stay just as tangled and the scope grew, revert that change.
- **Apply the lines from the guidance.** Over the split line, splitting is the default. Keep a file over it only with a serious reason and a reopen condition. A serious reason is evidence that splitting would leave the behavior unprovable, would break a public path or path-based mocks, or would only add value-passing layers and file hops. "It does one job" alone does not keep it. Between the review line and the split line, split only if two jobs are mixed (section 2C). Below the review line, size is only a signal.
- **Review the whole area by user flow.** Trace every flow, not only the biggest files. Include small files and side folders. Many merge candidates live in files under the line.
- **Do not call an area done** while an over-line file has no verdict, or while one scenario still runs through several copies of the same rule or flow.
- **Count "places to edit" as well as tokens.** For a rule, count how many places change when one more case is added. Example: a rule copied into three places costs three edits per new case, and one after merging.

**Actions and when they apply.** Name the action per candidate; section 2 has the detail per shape.

| Action | Applies when |
|---|---|
| Delete | There is evidence of no current caller: callers across the whole repository, including imports under another name (`import sync as common` then `common.<name>`), dynamic registration and settings, and public entry points, whichever apply. When the code is a behavior (a filter, a check) rather than an unused name, read why it was added first (the `logic-check` skill, §4). |
| Split | The piece can be named as one job, the owner of its inputs, return value or state is clear, and the feature is easier to find or fix afterwards. All three. |
| Merge | Several places interpret the same source data or implement the same product rule and must change together. Pin each caller's exceptions, defaults and failure behavior in tests, and keep the differences at each caller (2A, 2B). |
| Move | One feature's files are scattered and putting them together makes the entry point and the place to edit obvious. Move even when the reading amount stays the same, if the location becomes clear. Keep each file's role and the existing import paths (2G). |
| Reshape | Several paths keep the same state or rule separately, so moving files leaves the problem. Pick one owner of the source data and state, compare before and after on one representative path, then widen (2C, "consider a rewrite"). |
| Keep or defer | A big file under the split line does one job and further splits only add value passing or file hops; or callers have different rules; or the existing behavior is hard to prove. Record a reopen condition. |

## 2. Problem shapes

Each shape has a way to recognize it, a way to cut or merge it, and a way to prove the result.

### 2A. Same rule in several places → merge

- **Recognize.** Ask "if I add one more case, how many places change?" Grep for the literal: the same table, constant set, predicate, or query fragment. Two or more hits are a candidate. With only two copies, pin each caller's differences in tests before sharing; from three copies on, sharing is the default to examine (AHA: avoid hasty abstractions). Then compare the copies line by line. Mark each pair as identical, already diverged, or intentionally different. When a pattern shows up in many places, make a table first: one row per place, one column per side effect it performs (audit log, cache clear, snapshot, outbound send), and the user action that reaches it. Share only among the rows that really match.
- **Merge.** Identical copies move to one owner at the lowest layer that every caller can import without a cycle. Constants and pure predicates go first. Keep caller-specific defaults, fallback text, and failure behavior at the caller.
- **Do not merge** copies that already diverged until someone decides which behavior is right. That is a bug candidate, not a refactor. Do not merge when the copies produce different outward text (log strings, error bodies, default labels), when they serve different public contracts, or when they change for different reasons. Do not merge when one copy needs the value from an earlier moment: checkout needs today's fee, a refund needs the fee that was charged. Such copies agree until the rule changes.
- **Prove.** Pin each caller's current output with a test first. After the merge, break the shared function on a scratch copy and check that every caller's test fails.
- **Example.** A small lookup table is written out in two files. Adding an entry means reading both files. After moving it to one constant, the task reads only the constant. A third look-alike check mirrors a rule of an external system. That is a different rule, so it stays.

### 2B. Same flow built several ways → merge the steps that are really the same

- **Recognize.** One user scenario is served by several pipelines, each assembling the same thing: a preview, a public page and an API each building the same list; or a screen that loads the same list from two endpoints.
- **Build a step table before deciding.** One row per step (parse request, load rows, build query, hide items, place pinned items, compute page window, fetch, shape response, handle failure). One column per pipeline. Mark each cell same, different, or only here. For every "different" cell, write the input that makes the outputs diverge, who sees the difference, and whether it is intended.
- **Merge** only rows marked same, starting with pure arithmetic. Keep public contracts separate: request parameters, response shape, error codes, cache layers. A difference that changes what users see is a product decision. Do not fold it into a refactor. When the differences add up to several rules for the same thing, write it up as a redesign idea (2I).
- **Prove.** For a new pure function that replaces several formulas, compare old and new on many random inputs plus the edge cases from the step table. Remember that a before/after harness compares each pipeline with its own baseline. It does not show that the pipelines agree with each other. Add a cross-pipeline test where the agreement matters.
- **Example (server).** A public page, an API and a preview each assemble the same list. Write the steps of all three in one table. Request parsing, cache, response shape and error codes differ by contract and stay apart. Page arithmetic exists in three copies, so a new ordering rule means editing every copy. The plan: delete dead branches first, then write one pure page-plan function proven by a random comparison against the old formulas, then point the last pipeline at it. Differences that users would see go to the owner as decisions.
- **Example (frontend).** An editor reads its list from one endpoint while its preview uses another. Moving the state into one reducer shrinks the component a little but leaves several paths overwriting the list. The real fix is one read path. Compare the two endpoints on every page, empty and error case a screen can reach before you remove a read path. Matching first pages are not enough.

### 2C. One file mixing responsibilities → split

- **Recognize two mixed jobs.** The two groups of code rarely call each other, and they change for different reasons (pure computation and external side effects, read path and write path, screen A and screen B). When the history is long enough, edits that touched only one side over the last 90 days confirm it. In a new, imported or shallow-cloned repository, decide from callers, the state each group owns and the contract each serves, and say that history was not available. One job that is merely long does not need a split below the split line.
- **Find the seam.** Group functions by callers, by the state each reads or writes, and by name. A dependency matrix with hub files removed (the page, files used by 30+ others) suggests clusters: a good cut leaves the cells inside blocks, so each new file uses what its own job needs and the pieces barely use each other. If the two sides keep passing each other's variables and functions after the cut, it is the wrong place. Modularity clustering (Newman, splitting by eigenvectors) finds groups that use each other a lot and the outside little; its output is a candidate, and a person names the groups. In one frontend, groups by screen scored Q 0.28 and groups by feature 0.52: the boundary was features, not screens. Confirm with history: pairs that changed together should land in the same group. If you cannot name a piece in one short phrase, it is not a seam.
- **Consider a rewrite too.** When several paths overwrite the same state, a split keeps the paths. Try removing a path on one representative case before you commit to a split (2B, frontend example).
- **Cut in this order:** pure computation, then storage reads, then orchestration. Keep the original class or module as the entry while callers move. When the last caller moves, delete the forwarding names in the same wave (section 2D), unless outside consumers cannot be ruled out (the re-export rule in [server code](server-code.md)).
- **Prove.** Use the boundary records in [server code](server-code.md) and, for frontend, section 2G. Check that moved definitions are unchanged (an AST comparison of each moved function works).
- **Example (server).** One large class holds many stateless methods: build a query, count, page, and read related data. The task "change how the query is built" means opening the whole file. Go in steps: delete unused methods, extract the pure parts, then the reads, then the orchestration, then remove one layer of delegation. Estimate the reading scope per task before you start and measure it again at the end.
- **Example (frontend).** One editor component holds the form, the list, drafts, saving and sending. Split it in the order of section 3. Total tokens grow a little because of new imports and prop types. Judge by reading scope, not total size.

### 2D. Leftover bridges and declared front doors

- **Recognize.** A module re-exports a name it does not define. Count the callers that import it through that module (an AST scan, not grep). Watch for the same name importable from two places, and test patches on a name the module never reads.
- **Decide by who goes through it.**
  - Callers in the same package go to the defining module, and the re-export is deleted, but only when no consumer outside the repository can import that path (see [server code](server-code.md), front doors). A bridge that remains only because the code moved hides which copy is real and lets a test patch the wrong object silently.
  - Callers outside the package (adapters, other apps) may keep one entry point on purpose. Declare it: list it in `__all__`, comment it as the front door, or list its consumers in the repository guidance. A declared front door makes outside callers easier to maintain.
  - A path that is stored as a string (queued job names, scheduled tasks, settings entries) stays until no stored row holds the old string.
- **Prove.** After moving a patch target, break the real implementation on a scratch copy and check that the test fails. Lint for unused imports after deleting the re-export.
- **Example.** After a module is split out, the old module still re-exports its names. Files in the same folder import through the old module, and so do a few outside callers. Point the in-folder files at the new module, and keep the old one as a declared front door for the outside callers. In the same sweep, look for test fixtures that patch a name the module never reads. Such tests pass only because they never take the path that reads the real name.

### 2E. Over-split tiny modules → merge

- **Recognize.** A file imported from exactly one place, small enough that merging stays under the line, and with no job of its own: it only forwards values or wraps one call. Typical causes: a shared body was extracted and thin adapters stayed on both sides; a wrapper on the page side and another on the component side; a single-use helper split out of a file that was already small. Signals from a split: new import cycles, more cross-group links, a child component taking 20 or more props, a PR whose net added lines are large compared with the lines it moved, or "to fix one button I open 7 files".
- **Do not merge** a file that isolates a heavy library or a lazy-loading boundary, is a declared front door, belongs to a different layer (UI, data access, pure logic, types), changes for a different reason, would push the result near the line, or is generated. A file with its own tests is not exempt: if it is still a pure pass-through, merge it and move its tests to the caller's test file, keeping each assertion.
- **Merge** into the single caller as a non-exported function, or move a layer back into its parent. When the problem is finding things, not file count, prefer folders over merging.
- **Example.** A type file is split by topic into many small files. That creates import cycles and more links between groups. Re-grouping by what is used together removes the cycles, and the old import path keeps re-exporting. When you survey small files for over-splits, read them first: most turn out to be named jobs with their own tests, and only a few should be merged back. When a split leaves many files in one folder, merging small files does not fix navigation. Subfolders with a README that says where to start and how data flows do.

### 2F. Names nobody understands → rename the code, keep stored values

- **Recognize.** The owner or a reviewer cannot say what a name means. A comment calls the only live path a "backward-compatibility wrapper". A stored value's name says something other than what the code uses it for.
- **Rename** code constants, identifiers and comments. Keep stored values and API values when another program reads them, and say so next to the constant. A state-only migration (no SQL) is fine. Fix comments that describe removed paths in the same change.
- **Example.** Rows carry a `source` of "manual" or "rule", which really means "chosen by a person or not". Rename the constants to say that. Keep the stored strings when another program compares against them.

### 2G. Frontend editor: components, hooks and state

- **Order:** pure functions first (with plain unit tests), then state with its effects into hooks, then visible pieces into components, the page last.
- **Pin what a move can break:** requests per edit (count them before touching effect dependencies), late responses, initialization and restore order, mount count of layout components, focus, drag state lifetime, memoized values, time zones. In one split the page layout mounted twice after loading finished. The old tests mocked the layout and missed it. A mount-count test now pins it.
- **Paths:** keep a re-export at the old path by default. This is the default for frontend (TypeScript) code; server code follows 2D (keep only declared front doors), and both take precedence over generic advice to delete the old API in the same wave. Callers that are not changed mean fewer files to review and no path mock that silently misses. Exception: inside one app, with few callers (under a few dozen), and when type checks and tests catch every changed path, the same change may update the import lines; say "N files changed only their import path" in the change description. Libraries and code used by several teams always keep the re-export. Mark an intended bridge with the line `// refactor-check: keep re-export` so the check lists it as kept. Files with high fan-in, or patched by path in tests, keep their path and names.
- **Path mocks:** a test that mocks the old path silently stops mocking when callers move. Count the tests that mock by path while you build the dependency map. Keep pages that a router lazy-loads at their path and default export.
- **Placement:** a piece used by one screen lives in that screen's folder. Move it to a shared folder when a second screen really uses it.
- **Share the rule, keep the sources.** Opening from the server, restoring a draft and copying another record each filled the same form. Each fetch stays. The rule that parses data into form state is shared, and each path has a test that fails if one field is dropped. Two panels that looked alike shared only the body (search, rows, photo, move). Slot numbers, ordering, wording and unpin behavior stayed in each panel.

### 2H. Comments and folder guides

- **Comments.** List comments in the area that describe something gone or wrong: a removed path or old file name, a "temporary" or "backward-compatibility" note on the only live path, a rule the code no longer follows, a ticket or session name. Also list comments that add nothing: ones that repeat what the next line says, commented-out code, change logs and dates kept in the file, and banners or separators with no information. Delete those. Keep comments that say why, a non-obvious constraint, or a value another program depends on. Fix or delete them in a docs-only slice or with the slice that touches the code. A stale comment once made two identical behaviors look different and sent a review after a bug that did not exist.
- **Folder guides.** For each folder of the area a newcomer would open, say whether a README exists, is missing, or is stale (names files or folders that moved). A guide is short: where to start (the entry file for each kind of change), one line per subfolder, where the API or data calls go, generated files not to edit by hand, and the command that runs this folder's tests. Propose a missing or stale guide as a docs-only slice, and update guides in the same slice that moves files.

### 2I. Several features that act on the same thing by different rules → redesign idea (proposal only)

- **Recognize.** Several user features change the same item or state, and each follows its own rule. Example: one feature ignores a list's filters, a second follows them, and a third changes neither. A step table (2B) or a merge table (2A) shows the rows that differ on purpose or by accident, and moving code does not make the rules simpler.
- **Write a redesign idea, separate from the slices.** This is a behavior change, so it is never a slice and never implemented under this skill. Put it in its own block after the slices:
  1. **Current rules table.** One row per feature, one column per situation (condition matches, condition does not match, item hidden, item unavailable, two features on one item). Each cell is what the user sees now, with path:line.
  2. **One or two simpler models.** For example, one state per item with a fixed order of precedence. For each model, list the cells that change: the original value → the new value, and who notices.
  3. **What it removes.** Rules, branches and places to edit that disappear, with the same counts as the slices.
  4. **Decision needed.** The questions the product owner must answer before anyone builds it.
- **Then stop.** If the owner picks a model, it becomes ordinary feature work with its own plan. Refactor slices that touch the same code go first, so the redesign starts from code whose current behavior is pinned by tests.
- **Do not** invent the precedence rules as facts. Mark guesses as guesses, and ask when a cell cannot be read from the code.

## 3. Order

0. **Map the dependencies first.** Who the target uses, who uses it, which screens or endpoints reach it, cycles and unused files. Use a real parser over the whole source tree, not a regex over import lines (a regex missed multi-line `import type`). Check "only this group uses it" against the whole tree, not only files with the same word in their name: another screen may use it. Have a fresh agent recount the map's numbers once; in one review it found five wrong.
1. **Pin behavior on the baseline.** Record the harness or characterization tests on the base commit before the first production edit. Adding tests or a harness for this is allowed and is not a production edit. Measure where the area's tests are thin at the same time and ship the missing tests first ([tests](tests.md) §1). Replay the same commit against itself once to show the harness is deterministic.
2. **Subtract.** Delete unreachable files, unused registrations and dead branches. Ship deletions in their own change. Merge identical copies of a rule in this step too, also in their own change. Shrink code before you relocate it: removing duplicates in a block before moving it means less to move.
3. **Pure functions, then reads, then orchestration** (server). **Pure functions, then hooks, then components, then the page** (frontend). When one file holds several sibling classes, move them to their own files first, then cut inside a class. Within a stage, start with the files that depend on the fewest others, and among over-line files put the top hotspots (most changed recently, weighted by size) first.
4. **Measure after each step**, not only at the end: over-line files, cross-group links, import cycles, reading scope. A jump from 41 over-line files to 5 in one step hides which step went wrong, and growing links or cycles show a split that made the structure more tangled.
5. **Keep behavior changes and performance changes out.** When preserved behavior differs, explain the difference first, and revert a regression the move introduced before going on. "Same behavior" does not mean keeping bugs. Put bugs found during the work in a list with a reproduction, and propose fixing each one by default, in its own change. When the fix changes results people see, give the owner the counts, original → new, and wait for the decision. A drop in query count (for example 215 to 16 queries to save 200 rows) is a performance change. It gets its own change and measurement.

## 4. Stop signals and size-line exceptions

Stop and re-check the cut when:

- understanding one feature means hopping across more than five files. Draw the actual reading path first;
- a new layer only passes values down;
- two half-files are used in one place and must always be read together;
- a new context or abstraction exists only to satisfy the size line;
- the next pieces would share many values and the area has no tests. Take the easy, independent chunks and stop.

A file over the line that changed at most twice in 90 days can go later in the order. Low churn alone is not a reason to keep it: it still gets its row, with a split slice or a serious reason and a reopen condition. A file a few percent over the line is trimmed, not cut: delete unused values and duplicate computation. If it is still over, keep it as a named exception. Accepted exceptions and their reasons:

- a generated lookup table. Splitting it still leaves one piece over the line, and it rarely changes;
- a root component left after a big split, where the remaining pieces share many values and some paths have no tests;
- three state or card files 3–5% over the line that trimming did not bring under;
- a file under the split line with dozens of path-based test patches, where moving costs more than it saves;
- framework model classes that must stay in the models module.

Every exception gets a reopen condition. Without one, nobody knows when to look again. Write conditions such as "when this function needs another fix" or "when the line changes". Lowering the review line can reopen a kept file.

## 5. Proof

- **Same-result harness.** Record scenarios on the base (outbound queries, responses, rows written) for every deploy configuration, then replay them on the branch. List the gaps the harness does not cover and cover them with focused tests.
- **Characterization tests** for uncovered paths, run on the base first. Their snapshots may change only by what was deleted; show the diff.
- **Existing consumers and stored data:** API and tool contracts, requests and responses, save, restore and import formats, and defaults for old data. List consumers you could not check in the report.
- **Changed-line coverage.** Measure which changed lines and branches the tests run, keep before-and-after tests passing on the base, and add unit tests for what the refactor created. A harness that matches says nothing about branches it never feeds. See [tests](tests.md).
- **Random equivalence** for a pure function that replaces several formulas: thousands of random inputs plus the named edge cases.
- **Break-it checks.** For every moved patch target and every new shared helper, break the real code on a scratch copy and see a test fail.
- **Query and call counts** where the code talks to a database, search engine or external API.
- **Unchanged moved code:** AST comparison of moved definitions; type errors compared as a set, not a count.
- **Frontend:** run the same user path on two builds and compare requests, save bodies and screen text. When a build talks to a production API, intercept writes instead of sending them.
- **Combined run:** before shipping a stack, run the full checks on one branch that holds every layer.

## 6. Shipping

- Before asking for push or merge, run the `logic-check` skill on the PR and put its block in the hand-over. Keep a part that needs a different reviewer in its own PR and ship it last, so the rest does not wait.
- Ship related layers as one PR, one commit per layer; split into more PRs only when reviewer, deploy check or revert unit really differs. Show the PR grouping in the plan. If several PRs remain, open one at a time: open, pass checks, merge, then rebase the next.
- Build and check one combined local branch first, then cut it into commit layers by git ancestry. Replay the layers on the base and diff against the combined branch. A fix that existed only on the combined branch was lost when layers were cut, and it surfaced as a failing database test in CI.
- Run the full test lanes at the base and the last commit. Intermediate commits run only the related tests.
- When the base branch moves, check which commits already landed, then rebase the remaining layers.
- Show reviewers the before and after as a dependency picture grouped and colored by feature, next to the reading-scope numbers per task. The picture should make it obvious that pieces got smaller and features stopped reaching into each other.

## 7. Keep going across sessions

Large cleanups outlive one session. Keep a status file with the current state, branches and the next single step. Keep the combined branch and PR layer order in it. Start each new session from a fixed prompt. Use the templates in [continuation](continuation.md).

- When you re-plan, carry over every item from earlier reviews (open, kept, deferred, found-not-fixed) with its state. Do not drop investigated items silently.
- After a round of slices, review again on the combined branch, not on the old base. The leftovers of the round itself show up there: bridges kept during moves, test fixtures copied by parallel branches, comments naming removed paths.
- After a batch merges, go through the open rows with the owner before planning the next round ([continuation](continuation.md) §Re-plan with the owner).
- Two more leftovers: a hand-written copy beside a helper the round just made shared (grep the helper's key expression), and a rule fixed in one caller while another function does the same job unchanged (list every function that does that job).
