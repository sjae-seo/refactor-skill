---
name: refactor
description: Review, plan, or carry out behavior-preserving code refactors, including investigation-only requests. Use when asked what to clean up, whether to share duplicate code, how to split by responsibility, or how to verify a structural change, including which tests to add before and after it and how much of the refactored code they cover. Also covers whole-area reviews. 동작 보존 리팩터링·리팩토링, 중복 공통화 검토, 책임별 분리, 미사용 코드 제거, 기능 영역 전체 점검, 리팩터링 전후 시험·커버리지 점검에 사용한다.
---

# Behavior-preserving refactoring

## Choose the mode

- **Confirm an unclear target first.** When the area, repository or layer is unclear (for example a feature that has both a server and a frontend part), ask once which one, naming the candidates you found, before reading in depth.
- **Review is the default.** An invocation by name, a request for candidates, an ambiguous request, or a request to refactor an area with no accepted proposal yet ("refactor the collections code") stays in review. Read code and collect evidence. Leave source, tests, and baseline artifacts untouched. Save a proposal only where requested.
- **Re-plan with the owner** when they want to go through waiting, deferred or won't-do rows: scope first, one row at a time, no edits until the list is decided ([continuation](references/continuation.md) §Re-plan with the owner). A request to audit which rules in an area are hard to follow goes to the `logic-check` skill.
- **Implement only after the user picks slices.** Edit when the user names the slices to change from a proposal ("implement slices 1 and 2") or asks for one specific, already-scoped change. Apply exactly those slices. A review recommendation or automatic skill selection is not approval to edit. Commits, pushes, and deploys follow the repository's workflow and existing authorization.

## Review and propose

Read the target checkout's guidance. If `~/.config/toolbox/company/refactor.md` exists, read it and the linked maintained rules and tool instructions for the task (without one, go on with the defaults in this skill; a team that has its own values starts the file from [config.example.md](config.example.md)). Use the same guidance when implementation was requested directly.

For an entire functional area or several connected flows, include the [area coverage table](references/area-review.md) and check it against the registered entry points. For API, service, job, or data-access code, read [server code](references/server-code.md): boundary records, name-based lookups such as path-based patches and dotted-string registrations, and split order. Use the same finding and proposal fields below for every actionable item.

To choose candidates and decide what to split, merge, keep, or do first, read [structure judgment](references/structure-judgment.md). For tests, read [tests](references/tests.md): a whole-area review measures where tests are thin on the baseline and proposes the tests-only change that comes first, and every slice names the tests that pin it.

1. Identify the exact baseline revision, feature entry point, and a concrete maintenance task. Trace callers across the repo, including runtime registration, public import paths, path-based mocks, and existing data where relevant. Use the score tools listed under [Tools](#tools). File size and graph scores help find candidates. Judge the change by the paths someone needs to read and edit for that task. Above the split line set in the repository guidance, splitting is the default: give every in-scope file over the line its own row with a split slice, or keep it only with a serious reason and a reopen condition. Below the line, size is only a signal.
2. Classify the action separately from its effect on behavior. Actions include delete, split, share, move, reshape, rename, clean up comments or docs, improve efficiency, fix a bug, and keep or defer. Mark behavior as expected equivalent, intended change, or unverified. Distinguish bugs discovered during review from regressions introduced by a refactor. Label suspected bugs with the missing reproduction. For efficiency work, identify what to measure before claiming a gain. Share rules that should change together, retain caller-specific behavior and public entry points, and delete only after checking live consumers.
3. Write the proposal. [This example](examples/area-review.md) shows the shape and the level of detail.
   - **Open with the judgments.** One line for each judgment in [structure judgment](references/structure-judgment.md) §1 (delete, split, merge, move, reshape, keep or defer) and two more lines, comments and folder guides (§2H): the slices it holds, or "none" with what was checked, so an empty judgment is visible rather than silently missing.
   - **For each slice, state:** the evidence and paths; the action and behavior effect; estimated **production files and test files**; **complexity and its reason**; execution order; baseline and verification steps.
   - **Reading scope:** the maintenance task's reading scope before and after, in the same unit.
   - **Suspected bugs:** estimate the reproduction slice first (usually zero production files) and say what remains unknown.
   - **Keep or defer:** give a reason and a condition for reopening.
   - **Redesign ideas:** when several features act on the same item or state by different rules, add a separate redesign-idea block after the slices ([structure judgment](references/structure-judgment.md) §2I): current rules table, one or two simpler models with what changes for users, what they remove, and the decisions needed. It is a proposal only, never a slice.
   - **Numbers:** give the command or path:line behind every number and keep raw tool outputs next to the proposal.
   - **Nothing to change is a valid result.** When no candidate makes the maintenance task cheaper, say so, list what you checked, and give each kept item its reopen condition. Do not offer a slice just to have one ([example](examples/leave-it-alone.md)).
   - **Before returning:** run the `--proposal` check from [Tools](#tools). It reads a file: when nobody asked for a saved proposal, use a temporary file outside the checkout.
   - **Ending:** when the work will take more than one session or PR, end with a draft status file and next-session prompt from [continuation](references/continuation.md). End actionable proposals with an invocation for the same skill, such as `$refactor, implement the proposed <slice> and run the listed checks`.
   - **Stop** after the proposal in review mode and ask which slices to implement.

## Implement and verify

For work that spans several sessions or PRs, keep the status file, layers, and next-session prompt in [continuation](references/continuation.md).

1. **Require an observed baseline before the first production edit.** Confirm the exact revision and the behavior this slice must preserve. Cite an executed comparison or matching CI result and record its command, inputs, relevant settings, output or known failure IDs. When evidence is missing, run a focused check on the pre-change implementation, adding a test first if necessary. Check that the evidence is usable before editing. If execution is blocked and the relevant behavior has no matching result, stop that slice and report the blocker. Before the first slice of an area, measure where its tests are thin and fill them in a tests-only change ([tests](references/tests.md) §1).
2. **Implement the authorized slice.** Preserve entry points and callers, including stored data and public contracts. Keep behavior fixes separate. Use the repo's existing harnesses and verification scripts. Change the comparison harness only when needed to capture behavior, and run the same version on both sides.
3. **Prove the comparison.** Rerun the same path and compare results and existing failure IDs. Compare the behavior that could break: UI state, focus, mount or request count; API contract, responses and writes; or job calls, retries and side effects. Run applicable baseline-versus-head static checks for exports, mocks, types and structure. Resolve new regressions without regenerating expectations to accept changed behavior. Report unavailable or skipped checks with the reason and coverage. The tools compare commits, so uncommitted edits pass unseen: commit the slice locally or use a snapshot commit ([tools](references/tools.md)). A matching harness is not enough: add unit tests for what the slice created, run the before-and-after tests on the baseline too, measure the changed lines and branches the tests run, and break a few places to see the tests fail ([tests](references/tests.md) §2–4). [This example](examples/merge-slice.md) runs one slice from baseline to report.
4. **Check who owns what you delete, and what production has.** Before deleting, name who added the code, when and why (`git log -S`, the pull request). If someone else added it and the reason may still hold, keep it and ask that person. For a change that decides whether stored data is valid, visible or included, and for any deletion, follow [server code](references/server-code.md) §Check every deploy branch and the stored data.
5. **Check the logic before asking to ship.** Whenever the owner asks whether a change is logically clean, and before every push or merge request, answer with the `logic-check` skill: decision trees before and after, one owner per piece of state, no new paths, failure and partial answers per entry, root fix versus smallest fix, and why any removed behavior existed ([example](examples/logic-check.md)).
6. **Report the same maintenance task before and after.** List the baseline and changed revision, the paths and comparable reading scope, exact checks and outcomes, changed-line and branch coverage before → after, and what remains unverified. Count paths once and use the same unit on both sides.
7. **When the team has to review or follow a multi-PR refactor, give them one page.** Follow [review page](references/review-page.md): why and what we gain, then progress, then what to review first. Write every behavior change and risk as the original value → the new value. For before-and-after flow pictures, agree on the pictures first (same file, §Before-and-after flow pictures).
8. **After a batch merges, re-plan.** Clean up merged branches and worktrees after checking them with `branch_leftovers.py`, then go through the open rows with the owner.

## Tools

`install.sh` at the top of this repository links the refactor tools into the scripts folder it prints (`== A. scripts -> …`): `~/.local/bin`. Below, `RUN` is `refactor-run` in that folder (`TOOLS/refactor-run`; it runs directly, from any working folder). When it is on `PATH`, type the bare name `refactor-run`: a permission rule for that name does not match the full path. Type `RUN <tool> <args>`, for example `RUN refactor_score BASE HEAD --repo DIR`: it finds the tool by name and starts it with a Python that can import `tiktoken` (the `{refactor_python}` setting, else one it searches for; `RUN --which` shows the choice). The bare tool name does not run.

Run `RUN --which` first. If it finds no Python with `tiktoken` it says so and stops (install one: `python3 -m venv ~/.venvs/refactor && ~/.venvs/refactor/bin/pip install tiktoken`). Without `tiktoken` the tools cannot count file sizes: the list of files over the split line is skipped and `--proposal` fails, although `--selftest` still exits 0 with a warning.

Read [tools](references/tools.md) before the first run. It says how to read each output, which `FAIL` needs a fix and which only needs a reason, the flags for vitest, bun and Node, and what to do when a tool does not run or the repository is neither Python nor TypeScript.

| When | Command |
| --- | --- |
| Start of a review: structure numbers and the files over the split line | `RUN refactor_score BASE BASE --repo DIR --only '<path regex of the area>'` |
| During a review of Python code: existing re-exports and test patches that bind nothing | `RUN refactor_check_py BASE BASE --repo DIR --only reexport,unbound-patch --path '<path regex of the area>'`. With the same commit twice it is an audit, so `FAIL` and exit 1 are normal before any change. |
| Before handing back a review | `RUN refactor_score BASE BASE --repo DIR --only '<path regex of the area>' --proposal <review file>`. It fails when a file over the line is not named in the review. It checks the name only, so read each row yourself. |
| After a change | `RUN refactor_score BASE HEAD --repo DIR`, then `RUN refactor_check_py BASE HEAD --repo DIR --limit <split line>` (Python) or `RUN refactor_check BASE HEAD --repo DIR --limit <split line>` (TypeScript). Here a `FAIL` is about your change. |
| Before the first slice and after each slice: which changed lines and branches the tests run | Run every suite with branch coverage into one file, then `RUN refactor_changed_cov --coverage COV.json --repo DIR --base BASE`. It reads `coverage json`, istanbul `coverage-final.json` and lcov. |
| Before-and-after tests: the same tests on the baseline and the refactored code | `RUN refactor_shared_tests --head DIR --base-tree <baseline checkout> --run '<test command with {files} {junit}>' FILE...` |
| Break-it check: break the code on purpose and see the tests fail | `RUN refactor_break_check --repo DIR --list BREAKS.json --run '<test command with {junit}>' --write` |
| Python: which lines only API-level tests reach | `REFACTOR_PYTHON=<repo's Python> RUN refactor_unit_share --repo DIR --data .coverage --only '<area regex>'` |

Team values such as the split line, the test runner and the tool paths belong in the settings file. [config.example.md](config.example.md) lists them.
